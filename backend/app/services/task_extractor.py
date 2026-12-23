"""Tasks noticed in what the user says, without being asked.

"Kal electricity bill bharna hai" puts "Electricity bill bharna" on the list, due tomorrow
morning; "maine bill bhar diya" ticks it off. Runs after the reply (a background job), for
turns where Raghvi did not already act on an explicit request: an explicit "task add
karo" / "remind me" is carried out before the reply by task_commands.

The model sees today's date in the user's timezone (so "kal" and "Friday" land on the
right day), the last few turns (so "haan, woh bhi" makes sense) and the pending list (so
nothing is added twice, and only real tasks are ticked off).
"""

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.task import Task
from app.services.ai.client import AIClient

logger = logging.getLogger(__name__)

# Pending titles shown to the model, newest due first.
PENDING_SHOWN = 30


@dataclass
class ExtractionContext:
    """What the model needs besides the message."""

    now: datetime  # in the user's timezone
    timezone: str = "UTC"
    conversation: list[dict[str, str]] = field(default_factory=list)
    pending: list[Task] = field(default_factory=list)
    said: str = ""  # the latest message: a time's clue must be in it


@dataclass
class Extraction:
    tasks: list[dict] = field(default_factory=list)
    completed: list[str] = field(default_factory=list)  # exact pending titles
    facts: list[str] = field(default_factory=list)  # personal facts, to remember


# Messages with nothing to save in them; no model call is made for these.
_SMALL_TALK = {
    "hi",
    "hii",
    "hello",
    "hey",
    "ok",
    "okay",
    "okk",
    "acha",
    "accha",
    "achha",
    "haan",
    "han",
    "hn",
    "hmm",
    "hmmm",
    "thanks",
    "thank you",
    "thanku",
    "ji",
    "bye",
    "nahi",
    "na",
    "yes",
    "no",
    "theek hai",
    "thik hai",
    "good",
    "nice",
    "cool",
    "great",
    "done",
}
# Shorter than this, a message can still hold a fact ("I'm vegan") but not a task.
MIN_TASK_LENGTH = 10

_FACTS_RULES = """
FACTS: also list explicit facts the user states about THEMSELVES or the people in their
life, in the latest message: where they live, work or study, family and friends (names,
relations, birthdays), pets, likes, diet, skills, health, life events. Each at most 10
words, third person, present tense, in English: "Lives in Pune", "Works at Flipkart",
"Sister's name is Asha", "Sister Asha's birthday is 5 March", "Is vegetarian" ("Pune
shift ho gaya" -> "Lives in Pune"). Only lasting facts: never today's mood or feelings
("aaj mood off hai"), never guesses, never tasks or plans (those go in "tasks"). None -> [].
"""
_FACTS_JSON = """,
  "facts": ["Lives in Pune"]"""


class TaskExtractor:
    """Find tasks (and finished tasks) in a chat message with the LLM."""

    EXTRACTION_PROMPT = """You keep the to-do list of Raghvi, a personal assistant.

Read the user's LATEST message to Raghvi. Save a task ONLY when it is something the USER
must do themselves LATER (a chore, deadline, errand, goal or plan). Most messages are
not tasks.

Today is {today} ({weekday}); the time is {clock} ({timezone}).

NOT tasks (return no tasks):
- Requests for Raghvi to do something now, in any language: check or read WhatsApp,
  email, calendar or news; send, reply to or draft a message or a meeting link; call
  someone; open an app; set an alarm or timer; search, explain, translate, summarise or
  "padh kar batao". Raghvi does these at once, so they never belong on the user's list.
- Questions, greetings, chit-chat, feelings, opinions and facts about the user.
- Something the user already did ("maine bill bhar diya").
- Anything already on the PENDING list below, even in other words.

Examples:
- "Check WhatsApp messages" -> no task
- "Check email for interview replies" -> no task
- "Padh kar batao kya hai" -> no task
- "Send HI message to Aadarsh on WhatsApp" -> no task
- "साहिल को व्हाट्सएप पर मैसेज भेजो" -> no task
- "Kal electricity bill bharna hai" -> task "Electricity bill bharna", date = tomorrow
- "I need to submit the assignment by Friday 5 pm" -> task "Submit the assignment",
  date = that Friday, time = "5 pm"
- "Shaam ko doodh bhi lana hai" -> task "Doodh lana", time = "evening" is not a clock
  time, so time = null, date = today
- "Roz subah padhai karni hai" -> habit "Padhai karna"
- "Roz subh 5 baje uth kar padhna hai" -> habit "Uth kar padhna", time = "05:00"
- "Is mahine Python seekhna hai" -> goal "Python seekhna", date = the month's last day

KIND of each task:
- task: a one-off thing done in one go on one day (bill, call, buy, submit). No day said
  -> it is for today (date = null).
- habit: something to do every day (roz, daily, har din, every morning). date = null;
  time = its daily time if said.
- goal: bigger work over days or weeks (learn, finish a project, prepare for an exam).
  date = its deadline if said, else null (a deadline is set for them).

FINISHED: only when the user says, in the past tense, that they have ALREADY done
something on the PENDING list ("maine rent bhar diya", "gym ho gaya", "I paid the
rent", "report bhej di"), put that task's title, copied exactly from the list, in
"completed". Talking about a task they still have to do ("gym jaana hai shaam ko",
"rent bharna hai") is NOT finished: leave "completed" empty. Never guess.

PENDING (their current list):
{pending}

RECENT CONVERSATION (for context only; read tasks from the LATEST message):
{conversation}

LATEST message: "{user_message}"

Return ONLY JSON:
{{
  "tasks": [
    {{
      "title": "short, in the user's own language and words, no day/time words",
      "kind": "task|habit|goal",
      "priority": "low|medium|high|urgent",
      "date": "YYYY-MM-DD or null (only if they said a day)",
      "time": "24-hour HH:MM, or 'H baje' when unclear, or null (see TIME)",
      "time_clue": "the user's words showing morning/evening, or null (see TIME)"
    }}
  ],
  "completed": ["exact pending title"]{facts_json}
}}
Priority: urgent for urgent/ASAP/zaroori today, high for important, low for "kabhi bhi"/
"when I have time", otherwise medium.
TIME: only if they said a clock time. Write it as 24-hour HH:MM ("05:00", "17:30") when
morning or evening is clear from what they MEAN: any word for morning, afternoon,
evening or night in any language or spelling, or what they will be doing (waking up is
morning, dinner is evening, going to sleep is night). If nothing in the message tells
morning from evening ("kal 8 baje bill bharna"), write "H baje" ("8 baje"). Never guess,
and never assume the more common one. time_clue: the word(s) in the message that show
morning or evening, copied exactly ("tadke", "dinner ke baad", "pm"); something that can
happen at either time (gym, a call, a bill) is no clue.{facts_rules}"""

    @staticmethod
    def is_question(message: str) -> bool:
        """A question asks Raghvi something; it is never a to-do for the user."""
        return message.strip().rstrip(".!। ").endswith("?")

    @staticmethod
    def build_prompt(
        user_message: str, context: ExtractionContext, with_facts: bool = False
    ) -> str:
        pending = "\n".join(f"- {t.title}" for t in context.pending[:PENDING_SHOWN]) or "(empty)"
        turns = []
        for turn in context.conversation[-6:]:
            who = "User" if turn.get("role") == "user" else "Raghvi"
            turns.append(f"{who}: {' '.join((turn.get('content') or '').split())[:300]}")
        return TaskExtractor.EXTRACTION_PROMPT.format(
            today=context.now.date().isoformat(),
            weekday=context.now.strftime("%A"),
            clock=context.now.strftime("%I:%M %p").lstrip("0"),
            timezone=context.timezone,
            pending=pending,
            conversation="\n".join(turns) or "(none)",
            user_message=user_message.replace('"', "'"),
            facts_rules=_FACTS_RULES if with_facts else "",
            facts_json=_FACTS_JSON if with_facts else "",
        )

    @staticmethod
    async def context_for(user_id: str, session: AsyncSession) -> ExtractionContext:
        from app.services.calendar_service import timezone_for
        from app.services.meeting_time import get_timezone
        from app.services.task_commands import pending_tasks
        from app.services.turn_requests import recent_conversation

        timezone = await timezone_for(user_id, session)
        conversation = await recent_conversation(user_id, session)
        return ExtractionContext(
            now=datetime.now(get_timezone(timezone)),
            timezone=timezone,
            # The latest message is shown on its own.
            conversation=conversation[:-1] if conversation else [],
            pending=await pending_tasks(user_id, session),
        )

    @staticmethod
    def is_small_talk(message: str) -> bool:
        words = " ".join(message.casefold().split()).strip(" .!?,।")
        return len(words) < 4 or words in _SMALL_TALK

    @staticmethod
    async def extract(
        user_message: str, context: ExtractionContext, with_facts: bool = False
    ) -> Extraction:
        """Tasks and finished tasks in ``user_message`` (and, ``with_facts``, personal facts
        too, in the same model call). Empty when there are none, or when the model fails
        (logged; nothing is invented)."""
        message = (user_message or "").strip()
        if not message or TaskExtractor.is_small_talk(message):
            return Extraction()
        # A question or a very short line is no task, but may still say something about
        # the user ("I live in Pune, any good cafes?").
        tasks_possible = len(message) >= MIN_TASK_LENGTH and not TaskExtractor.is_question(message)
        if not tasks_possible and not with_facts:
            return Extraction()
        try:
            client = AIClient()
            prompt = TaskExtractor.build_prompt(message, context, with_facts)
            response, _, _ = await client.send_message(
                messages=[{"role": "user", "content": prompt}],
                system_prompt="You are a task extraction system. Return only valid JSON.",
            )
            data = json.loads(_json_part(response))
        except json.JSONDecodeError as e:
            logger.warning(f"Failed to parse task extraction JSON: {e}")
            return Extraction()
        except Exception as e:
            logger.error(f"Task extraction failed: {e}")
            return Extraction()
        if not isinstance(data, dict):
            return Extraction()
        from app.services.memory.extractor import MemoryExtractor

        tasks, completed = [], []
        if tasks_possible:
            tasks = [t for t in data.get("tasks") or [] if isinstance(t, dict)]
            completed = [c for c in data.get("completed") or [] if isinstance(c, str)]
        facts = MemoryExtractor.clean_facts(data.get("facts")) if with_facts else []
        logger.info(f"Extracted {len(tasks)} tasks, {len(completed)} finished, {len(facts)} facts")
        return Extraction(tasks=tasks, completed=completed, facts=facts)

    @staticmethod
    async def extract_tasks(
        user_message: str,
        session: AsyncSession = None,
        context: ExtractionContext | None = None,
    ) -> list[dict]:
        """Just the new tasks in ``user_message`` (today in UTC when no context is given)."""
        from datetime import UTC

        context = context or ExtractionContext(now=datetime.now(UTC))
        return (await TaskExtractor.extract(user_message, context)).tasks

    @staticmethod
    async def process_message(
        user_id: str, message: str, session: AsyncSession, with_facts: bool = False
    ) -> list[Task]:
        """Add the tasks ``message`` mentions and tick off the ones it says are done; with
        ``with_facts``, also remember what it says about the user. One model call."""
        from app.services.memory.extractor import MemoryExtractor

        context = await TaskExtractor.context_for(user_id, session)
        context.said = message
        found = await TaskExtractor.extract(message, context, with_facts)
        created = await TaskExtractor.create_tasks_from_extraction(
            user_id=user_id, extracted_tasks=found.tasks, session=session, context=context
        )
        await TaskExtractor.complete_from_extraction(user_id, found.completed, context, session)
        if found.facts:
            await MemoryExtractor.save_facts(user_id, found.facts, session)
            await session.commit()
        return created

    @staticmethod
    async def complete_from_extraction(
        user_id: str, titles: list[str], context: ExtractionContext, session: AsyncSession
    ) -> list[Task]:
        """Mark done the pending tasks whose exact titles the model returned."""
        from app.services.task_service import TaskService

        wanted = {TaskExtractor._title_key(t) for t in titles}
        done = [t for t in context.pending if TaskExtractor._title_key(t.title) in wanted]
        for task in done:
            await TaskService.complete_task(
                user_id=str(user_id), task_id=str(task.id), session=session
            )
            logger.info(f"Task {task.id} marked done from chat")
        if done:
            await session.commit()
        return done

    @staticmethod
    async def create_tasks_from_extraction(
        user_id: str,
        extracted_tasks: list[dict],
        session: AsyncSession,
        context: ExtractionContext | None = None,
    ) -> list[Task]:
        """Create the extracted tasks, skipping any already pending, with a reminder when
        each is due."""
        from datetime import timedelta

        from app.models.task import TaskKind
        from app.services.reminder_service import ReminderService
        from app.services.request_understanding import checked_time
        from app.services.task_commands import (
            MORNING,
            Due,
            TaskTimeError,
            _without_clock,
            remind_at,
            resolve_due,
            task_clock,
        )
        from app.services.task_lifecycle import GOAL_DEFAULT_DAYS
        from app.services.task_service import TaskService

        created_tasks = []
        said = context.said if context is not None else ""
        for task_data in extracted_tasks:
            # A morning or evening the model can't show in their words is left unclear.
            if said and task_data.get("time"):
                task_data["time"] = checked_time(
                    str(task_data["time"]), task_data.get("time_clue"), said
                )
        if context is not None:
            pending = {TaskExtractor._title_key(t.title) for t in context.pending}
        else:
            pending = await TaskExtractor._pending_titles(user_id, session)

        for task_data in extracted_tasks:
            title_key = TaskExtractor._title_key(task_data.get("title") or "")
            if not title_key or title_key in pending:
                # Saying the same thing again must not add the same task twice.
                continue
            pending.add(title_key)
            try:
                kind = task_data.get("kind")
                if kind not in (k.value for k in TaskKind):
                    kind = TaskKind.TASK
                due = None
                legacy_due = None
                remind_time = None
                if kind == TaskKind.HABIT:
                    if task_data.get("time"):
                        try:
                            clock = task_clock(str(task_data["time"]))
                            remind_time = f"{clock.hour:02d}:{clock.minute:02d}"
                        except TaskTimeError:
                            # Nobody can be asked now: it is saved without a time and the
                            # next check-in asks for one (task_lifecycle.follow_up_context).
                            logger.info("Extracted habit has an unclear time; saved without one")
                elif context is not None and (task_data.get("date") or task_data.get("time")):
                    try:
                        due = resolve_due(task_data.get("date"), task_data.get("time"), context.now)
                    except TaskTimeError:
                        logger.info("Extracted task has an unusable time; saved without one")
                elif task_data.get("due_date"):
                    try:
                        legacy_due = datetime.fromisoformat(task_data["due_date"])
                    except ValueError:
                        logger.warning(f"Invalid due date format: {task_data['due_date']}")
                if kind != TaskKind.HABIT and due is None and legacy_due is None and context:
                    # Every task has a deadline: a one-off is for today, a goal gets a week.
                    days = GOAL_DEFAULT_DAYS if kind == TaskKind.GOAL else 0
                    at = datetime.combine(context.now.date() + timedelta(days=days), MORNING)
                    due = Due(at.replace(tzinfo=context.now.tzinfo), has_time=False)

                priority = task_data.get("priority") or "medium"
                if priority not in ("low", "medium", "high", "urgent"):
                    priority = "medium"
                title = " ".join(str(task_data["title"]).split())
                # "Flat dhoondhna hai" -> "Flat dhoondhna": the list holds the thing to do.
                title = re.sub(r"\s+(?:hai|hain|he)$", "", title, flags=re.IGNORECASE)
                if task_data.get("time"):
                    title = _without_clock(title)
                task = await TaskService.create_task(
                    user_id=user_id,
                    title=title[:1].upper() + title[1:],
                    description=task_data.get("description"),
                    priority=priority,
                    due_date=due.utc() if due else legacy_due,
                    auto_extracted=True,
                    session=session,
                    kind=kind,
                    remind_time=remind_time,
                )
                if due is not None and context is not None:
                    await remind_at(task, due, context.now, session)
                elif task.due_date:
                    await ReminderService.auto_create_reminders_for_task(task, session)

                created_tasks.append(task)
                logger.info(f"Created task: {task.title}")

            except Exception as e:
                logger.error(f"Failed to create task: {e}")
                continue

        if created_tasks:
            await session.commit()

        return created_tasks

    @staticmethod
    def _title_key(title: str) -> str:
        return " ".join(title.casefold().split())

    @staticmethod
    async def _pending_titles(user_id: str, session: AsyncSession) -> set[str]:
        from app.services.task_commands import pending_tasks

        return {TaskExtractor._title_key(t.title) for t in await pending_tasks(user_id, session)}


def _json_part(response: str) -> str:
    response = (response or "").strip()
    if "```json" in response:
        return response.split("```json")[1].split("```")[0].strip()
    if "```" in response:
        return response.split("```")[1].split("```")[0].strip()
    return response


def get_task_extractor() -> TaskExtractor:
    """Get task extractor instance."""
    return TaskExtractor()
