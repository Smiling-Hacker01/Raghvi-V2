"""Automatic task extraction from chat messages using LLM."""

import json
import logging
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.task import Task
from app.services.ai.client import AIClient

logger = logging.getLogger(__name__)


class TaskExtractor:
    """Extract tasks from user messages using LLM.

    Features:
    - Understands natural language goals
    - Extracts title, description, priority, due dates
    - Lightweight and fast (temperature=0, 200 tokens)
    - Graceful failures (returns empty list if no tasks found)
    """

    EXTRACTION_PROMPT = """You keep the to-do list of Raghvi, a personal assistant.

Read the user's message to Raghvi. Save a task ONLY when it is something the USER
must do themselves LATER (a chore, deadline, goal or plan). Most messages are not tasks.

For each task found, return a JSON object with:
{{
  "tasks": [
    {{
      "title": "Brief task name (max 100 chars)",
      "description": "Detailed description if mentioned",
      "priority": "low|medium|high|urgent",
      "due_date": "YYYY-MM-DD or null if not mentioned"
    }}
  ]
}}

NOT tasks (return an empty list):
- Requests for Raghvi to do something now, in any language: check or read WhatsApp,
  email, calendar or news; send, reply to or draft a message or a meeting link; call
  someone; set an alarm or timer; search, explain, translate, summarise or "padh kar
  batao". Raghvi does these at once, so they never belong on the user's list.
- Questions, greetings, chit-chat, feelings, opinions and facts about the user.
- Something the user already did ("maine bill bhar diya").

Examples:
- "Check WhatsApp messages" -> no task
- "Check email for interview replies" -> no task
- "Padh kar batao kya hai" -> no task
- "Send HI message to Aadarsh on WhatsApp" -> no task
- "साहिल को व्हाट्सएप पर मैसेज भेजो" -> no task
- "Kal electricity bill bharna hai" -> task "Electricity bill bharna", due tomorrow
- "I need to submit the assignment by Friday" -> task "Submit the assignment"

Guidelines:
- Write the title in the user's own language and words, short
- Priority: high for "urgent/ASAP/immediately", urgent for "today/tomorrow",
  medium for "soon", low for "eventually/when I have time"
- Due dates: Parse natural language ("end of Q1" → March 31, "next month" → +30 days)
- Return empty tasks list if no goals mentioned
- Be conservative: only extract if clearly stated

User message: "{user_message}"

Return ONLY valid JSON, no other text."""

    @staticmethod
    def is_question(message: str) -> bool:
        """A question asks Raghvi something; it is never a to-do for the user."""
        return message.strip().rstrip(".!। ").endswith("?")

    @staticmethod
    async def extract_tasks(
        user_message: str,
        session: AsyncSession = None,
    ) -> list[dict]:
        """Extract tasks from user message.

        Args:
            user_message: User's chat message
            session: Database session (for storing)

        Returns:
            List of extracted task dicts
        """
        if not user_message or len(user_message) < 10:
            return []
        if TaskExtractor.is_question(user_message):
            return []

        try:
            # Create extraction prompt
            prompt = TaskExtractor.EXTRACTION_PROMPT.format(user_message=user_message)

            # Call LLM with temperature=0 for deterministic extraction
            client = AIClient()
            response, _, _ = await client.send_message(
                messages=[{"role": "user", "content": prompt}],
                system_prompt="You are a task extraction system. Return only valid JSON.",
            )

            # Parse JSON response
            response = response.strip()

            # Extract JSON from response (in case there's extra text)
            if "```json" in response:
                response = response.split("```json")[1].split("```")[0].strip()
            elif "```" in response:
                response = response.split("```")[1].split("```")[0].strip()

            extracted = json.loads(response)
            tasks = extracted.get("tasks", [])

            logger.info(f"Extracted {len(tasks)} tasks from message")

            return tasks

        except json.JSONDecodeError as e:
            logger.warning(f"Failed to parse task extraction JSON: {e}")
            return []
        except Exception as e:
            logger.error(f"Task extraction failed: {e}")
            return []

    @staticmethod
    async def create_tasks_from_extraction(
        user_id: str,
        extracted_tasks: list[dict],
        session: AsyncSession,
    ) -> list[Task]:
        """Create Task records from extracted data.

        Args:
            user_id: User's UUID
            extracted_tasks: List of task dicts from extractor
            session: Database session

        Returns:
            List of created Task objects
        """
        from app.services.reminder_service import ReminderService
        from app.services.task_service import TaskService

        created_tasks = []
        pending = await TaskExtractor._pending_titles(user_id, session)

        for task_data in extracted_tasks:
            title_key = TaskExtractor._title_key(task_data.get("title") or "")
            if not title_key or title_key in pending:
                # Saying the same thing again must not add the same task twice.
                continue
            pending.add(title_key)
            try:
                # Parse due date
                due_date = None
                if task_data.get("due_date"):
                    try:
                        due_date = datetime.fromisoformat(task_data["due_date"])
                    except ValueError:
                        logger.warning(f"Invalid due date format: {task_data['due_date']}")

                # Create task
                task = await TaskService.create_task(
                    user_id=user_id,
                    title=task_data.get("title", "Untitled Task"),
                    description=task_data.get("description"),
                    priority=task_data.get("priority", "medium"),
                    due_date=due_date,
                    auto_extracted=True,
                    session=session,
                )

                if task.due_date:
                    await ReminderService.auto_create_reminders_for_task(task, session)

                created_tasks.append(task)
                logger.info(f"Created task: {task.title}")

            except Exception as e:
                logger.error(f"Failed to create task: {e}")
                continue

        # Commit all at once
        if created_tasks:
            await session.commit()

        return created_tasks

    @staticmethod
    def _title_key(title: str) -> str:
        return " ".join(title.casefold().split())

    @staticmethod
    async def _pending_titles(user_id: str, session: AsyncSession) -> set[str]:
        from sqlalchemy import select

        from app.models.task import TaskStatus

        rows = await session.execute(
            select(Task.title).where(
                Task.user_id == str(user_id),
                Task.status == TaskStatus.PENDING,
                Task.deleted_at.is_(None),
            )
        )
        return {TaskExtractor._title_key(t) for t in rows.scalars()}


def get_task_extractor() -> TaskExtractor:
    """Get task extractor instance."""
    return TaskExtractor()
