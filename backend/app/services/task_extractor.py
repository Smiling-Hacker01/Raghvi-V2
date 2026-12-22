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


@dataclass
class Extraction:
    tasks: list[dict] = field(default_factory=list)
    completed: list[str] = field(default_factory=list)  # exact pending titles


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
      "priority": "low|medium|high|urgent",
      "date": "YYYY-MM-DD or null (only if they said a day)",
      "time": "like 5 pm / 17:00 / 5 baje, or null (only if they said a clock time)"
    }}
  ],
  "completed": ["exact pending title"]
}}
Priority: urgent for urgent/ASAP/zaroori today, high for important, low for "kabhi bhi"/
"when I have time", otherwise medium."""

    @staticmethod
    def is_question(message: str) -> bool:
        """A question asks Raghvi something; it is never a to-do for the user."""
        return message.strip().rstrip(".!। ").endswith("?")

    @staticmethod
    def build_prompt(user_message: str, context: ExtractionContext) -> str:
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
    async def extract(user_message: str, context: ExtractionContext) -> Extraction:
        """Tasks and finished tasks in ``user_message``. Empty when there are none, or when
        the model fails (logged; nothing is invented)."""
        if not user_message or len(user_message) < 10 or TaskExtractor.is_question(user_message):
            return Extraction()
        try:
            client = AIClient()
            response, _, _ = await client.send_message(
                messages=[
                    {"role": "user", "content": TaskExtractor.build_prompt(user_message, context)}
                ],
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
        tasks = [t for t in data.get("tasks") or [] if isinstance(t, dict)]
        completed = [c for c in data.get("completed") or [] if isinstance(c, str)]
        logger.info(f"Extracted {len(tasks)} tasks, {len(completed)} finished")
        return Extraction(tasks=tasks, completed=completed)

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
    async def process_message(user_id: str, message: str, session: AsyncSession) -> list[Task]:
        """Add the tasks ``message`` mentions and tick off the ones it says are done."""
        context = await TaskExtractor.context_for(user_id, session)
        found = await TaskExtractor.extract(message, context)
        created = await TaskExtractor.create_tasks_from_extraction(
            user_id=user_id, extracted_tasks=found.tasks, session=session, context=context
        )
        await TaskExtractor.complete_from_extraction(user_id, found.completed, context, session)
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
        from app.services.reminder_service import ReminderService
        from app.services.task_commands import TaskTimeError, remind_at, resolve_due
        from app.services.task_service import TaskService

        created_tasks = []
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
                due = None
                legacy_due = None
                if context is not None and (task_data.get("date") or task_data.get("time")):
                    try:
                        due = resolve_due(task_data.get("date"), task_data.get("time"), context.now)
                    except TaskTimeError:
                        logger.info("Extracted task has an unusable time; saved without one")
                elif task_data.get("due_date"):
                    try:
                        legacy_due = datetime.fromisoformat(task_data["due_date"])
                    except ValueError:
                        logger.warning(f"Invalid due date format: {task_data['due_date']}")

                priority = task_data.get("priority") or "medium"
                if priority not in ("low", "medium", "high", "urgent"):
                    priority = "medium"
                title = " ".join(str(task_data["title"]).split())
                task = await TaskService.create_task(
                    user_id=user_id,
                    title=title[:1].upper() + title[1:],
                    description=task_data.get("description"),
                    priority=priority,
                    due_date=due.utc() if due else legacy_due,
                    auto_extracted=True,
                    session=session,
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
