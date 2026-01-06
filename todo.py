#!/usr/bin/env python3
"""
Terminal To-Do CLI App
A minimal, fast task management application
"""

import sys
import os
import json
import argparse
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional, Literal
import subprocess

# Fix Windows console encoding
if sys.platform == 'win32':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')


# ==================== MODELS ====================

TaskStatus = Literal['pending', 'done']


class Task:
    def __init__(self, task_id: int, description: str, status: TaskStatus = 'pending',
                 created_at: Optional[str] = None, updated_at: Optional[str] = None):
        self.id = task_id
        self.description = description
        self.status = status
        self.created_at = created_at or datetime.utcnow().isoformat() + 'Z'
        self.updated_at = updated_at

    def to_dict(self) -> Dict:
        return {
            'id': self.id,
            'description': self.description,
            'status': self.status,
            'created_at': self.created_at,
            'updated_at': self.updated_at
        }

    @staticmethod
    def from_dict(data: Dict) -> 'Task':
        return Task(
            task_id=data['id'],
            description=data['description'],
            status=data['status'],
            created_at=data.get('created_at'),
            updated_at=data.get('updated_at')
        )


class TaskList:
    def __init__(self, version: str = '1.0', tasks: Optional[List[Task]] = None):
        self.version = version
        self.tasks = tasks or []

    def to_dict(self) -> Dict:
        return {
            'version': self.version,
            'tasks': [task.to_dict() for task in self.tasks]
        }

    @staticmethod
    def from_dict(data: Dict) -> 'TaskList':
        return TaskList(
            version=data.get('version', '1.0'),
            tasks=[Task.from_dict(t) for t in data.get('tasks', [])]
        )


class ValidationError(Exception):
    def __init__(self, field: str, message: str):
        self.field = field
        self.message = message
        super().__init__(f"Validation error for {field}: {message}")


# ==================== STORAGE SERVICE ====================

class StorageService:
    def __init__(self, data_path: str):
        self.data_path = Path(data_path)

    def load(self) -> TaskList:
        """Load tasks from JSON file"""
        try:
            with open(self.data_path, 'r', encoding='utf-8') as f:
                data = json.load(f)

            # Validate unique IDs
            task_list = TaskList.from_dict(data)
            ids = [task.id for task in task_list.tasks]
            if len(ids) != len(set(ids)):
                raise ValidationError('id', 'Duplicate task IDs detected in data file')

            return task_list

        except FileNotFoundError:
            # First run - return empty task list
            return TaskList()
        except json.JSONDecodeError:
            # Corrupted JSON - try backup
            print('Corrupted data file, attempting to restore from backup...')
            return self._load_from_backup()

    def save(self, task_list: TaskList) -> None:
        """Save tasks to JSON file using atomic write"""
        # Ensure directory exists
        self.data_path.parent.mkdir(parents=True, exist_ok=True)

        # Create backup
        self._create_backup()

        # Atomic write: write to temp file first
        temp_path = self.data_path.with_suffix(f'.tmp.{os.getpid()}')

        try:
            with open(temp_path, 'w', encoding='utf-8') as f:
                json.dump(task_list.to_dict(), f, indent=2)

            # Atomic rename
            temp_path.replace(self.data_path)

        except Exception as e:
            # Cleanup temp file if rename fails
            if temp_path.exists():
                temp_path.unlink()
            raise e

    def _create_backup(self) -> None:
        """Create backup of existing data file"""
        try:
            backup_path = self.data_path.with_suffix('.backup')
            if self.data_path.exists():
                import shutil
                shutil.copy2(self.data_path, backup_path)
        except Exception:
            pass  # Ignore backup errors

    def _load_from_backup(self) -> TaskList:
        """Load from backup file"""
        try:
            backup_path = self.data_path.with_suffix('.backup')
            with open(backup_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return TaskList.from_dict(data)
        except Exception:
            print('Backup unavailable, starting with empty task list')
            return TaskList()


# ==================== TASK SERVICE ====================

class TaskService:
    def __init__(self, storage: StorageService):
        self.storage = storage

    def add_task(self, description: str) -> Task:
        """Add a new task"""
        if not description or not description.strip():
            raise ValidationError('description', 'Description cannot be empty')

        if len(description) > 200:
            raise ValidationError('description', 'Description too long (max 200 characters)')

        task_list = self.storage.load()
        task_id = self._generate_next_id(task_list.tasks)

        new_task = Task(
            task_id=task_id,
            description=description.strip(),
            status='pending'
        )

        task_list.tasks.append(new_task)
        self.storage.save(task_list)

        return new_task

    def list_tasks(self, status_filter: Optional[TaskStatus] = None) -> List[Task]:
        """List tasks with optional status filter"""
        task_list = self.storage.load()
        tasks = task_list.tasks

        if status_filter:
            tasks = [t for t in tasks if t.status == status_filter]

        # Sort by created_at descending
        tasks.sort(key=lambda t: t.created_at, reverse=True)
        return tasks

    def get_task_by_id(self, task_id: int) -> Task:
        """Get a specific task by ID"""
        task_list = self.storage.load()
        for task in task_list.tasks:
            if task.id == task_id:
                return task
        raise ValidationError('id', f'Task with ID {task_id} not found')

    def update_task(self, task_id: int, description: Optional[str] = None,
                    status: Optional[TaskStatus] = None) -> Task:
        """Update task description and/or status"""
        task_list = self.storage.load()

        for i, task in enumerate(task_list.tasks):
            if task.id == task_id:
                if description:
                    if not description.strip():
                        raise ValidationError('description', 'Description cannot be empty')
                    if len(description) > 200:
                        raise ValidationError('description', 'Description too long (max 200 characters)')
                    task_list.tasks[i].description = description.strip()

                if status:
                    task_list.tasks[i].status = status

                task_list.tasks[i].updated_at = datetime.utcnow().isoformat() + 'Z'

                self.storage.save(task_list)
                return task_list.tasks[i]

        raise ValidationError('id', f'Task with ID {task_id} not found')

    def delete_task(self, task_id: int) -> None:
        """Delete a task by ID"""
        task_list = self.storage.load()

        for i, task in enumerate(task_list.tasks):
            if task.id == task_id:
                task_list.tasks.pop(i)
                self.storage.save(task_list)
                return

        raise ValidationError('id', f'Task with ID {task_id} not found')

    def toggle_task_status(self, task_id: int) -> Task:
        """Toggle task status between pending and done"""
        task = self.get_task_by_id(task_id)
        new_status = 'done' if task.status == 'pending' else 'pending'
        return self.update_task(task_id, status=new_status)

    @staticmethod
    def _generate_next_id(tasks: List[Task]) -> int:
        """Generate next unique ID"""
        if not tasks:
            return 1
        return max(task.id for task in tasks) + 1


# ==================== UTILITIES ====================

class Colors:
    """ANSI color codes"""
    GREEN = '\033[32m'
    RED = '\033[31m'
    YELLOW = '\033[33m'
    BLUE = '\033[34m'
    RESET = '\033[0m'
    DIM = '\033[2m'


def success(msg: str):
    print(f"{Colors.GREEN}✓{Colors.RESET} {msg}")


def error(msg: str):
    print(f"{Colors.RED}✗{Colors.RESET} {msg}")


def warning(msg: str):
    print(f"{Colors.YELLOW}⚠{Colors.RESET} {msg}")


def info(msg: str):
    print(f"{Colors.BLUE}ℹ{Colors.RESET} {msg}")


def format_relative(iso_date: str) -> str:
    """Format ISO date as relative time"""
    try:
        dt = datetime.fromisoformat(iso_date.replace('Z', '+00:00'))
        now = datetime.utcnow().replace(tzinfo=dt.tzinfo)
        diff = now - dt

        seconds = diff.total_seconds()

        if seconds < 60:
            return 'just now'
        elif seconds < 3600:
            minutes = int(seconds / 60)
            return f'{minutes} minute{"s" if minutes > 1 else ""} ago'
        elif seconds < 86400:
            hours = int(seconds / 3600)
            return f'{hours} hour{"s" if hours > 1 else ""} ago'
        elif seconds < 172800:
            return 'yesterday'
        else:
            days = int(seconds / 86400)
            return f'{days} day{"s" if days > 1 else ""} ago'
    except Exception:
        return iso_date


def get_data_path() -> str:
    """Get data file path from env or default"""
    if os.name == 'nt':  # Windows
        default = Path(os.environ.get('USERPROFILE', '')) / '.todo-app' / 'tasks.json'
    else:  # Unix-like
        default = Path(os.environ.get('HOME', '')) / '.todo-app' / 'tasks.json'

    env_path = os.environ.get('TODO_DATA_PATH')
    return env_path if env_path else str(default)


# ==================== COMMANDS ====================

def cmd_add(args):
    """Handle add command"""
    try:
        data_path = get_data_path()
        storage = StorageService(data_path)
        task_service = TaskService(storage)

        task = task_service.add_task(args.description)
        success(f"Task added successfully (ID: {task.id})")
        return 0

    except ValidationError as e:
        error(e.message)
        return 1
    except Exception as e:
        error(f"Cannot write to file: {e}")
        return 2


def cmd_list(args):
    """Handle list command"""
    try:
        data_path = get_data_path()
        storage = StorageService(data_path)
        task_service = TaskService(storage)

        status_filter = None
        if args.status and args.status != 'all':
            status_filter = args.status

        tasks = task_service.list_tasks(status_filter)

        if not tasks:
            info('No tasks found. Add a task to get started!')
            return 0

        print(f"\nTask List ({len(tasks)} task{'s' if len(tasks) > 1 else ''})")
        print('')
        print('ID  Status  Description              Created')
        print('─────────────────────────────────────────────')

        for task in tasks:
            icon = '✓' if task.status == 'done' else '◐'
            print(f"{task.id}   {icon}     {task.description}  {format_relative(task.created_at)}")

        print('')
        return 0

    except Exception as e:
        warning(f"Error: {e}")
        return 2


def cmd_update(args):
    """Handle update command"""
    try:
        data_path = get_data_path()
        storage = StorageService(data_path)
        task_service = TaskService(storage)

        task_id = args.id
        if task_id < 1:
            error('ID must be a positive integer')
            return 1

        update_data = {}
        if args.description:
            update_data['description'] = args.description
        if args.status:
            update_data['status'] = args.status

        if not update_data:
            info('No changes specified. Use --description or --status')
            return 2

        task = task_service.update_task(task_id, **update_data)
        success(f"Task updated successfully (ID: {task.id})")
        return 0

    except ValidationError as e:
        error(e.message)
        return 1
    except Exception as e:
        error(f"Error: {e}")
        return 3


def cmd_delete(args):
    """Handle delete command"""
    try:
        data_path = get_data_path()
        storage = StorageService(data_path)
        task_service = TaskService(storage)

        task_id = args.id
        if task_id < 1:
            error('ID must be a positive integer')
            return 1

        # Get task details first
        task = task_service.get_task_by_id(task_id)

        # Display task to delete
        print('')
        print('Task to delete:')
        print(f'  ID: {task.id}')
        print(f'  Description: {task.description}')
        print(f'  Status: {task.status}')
        print('')

        # Prompt for confirmation
        confirmed = input('Are you sure you want to delete this task? (y/n): ').strip().lower()

        if confirmed != 'y':
            info('Task not deleted')
            return 2

        # Delete the task
        task_service.delete_task(task_id)

        # Display success
        success(f'Task deleted successfully (ID: {task_id})')
        return 0

    except ValidationError as e:
        error(e.message)
        return 1
    except Exception as e:
        error(f"Error: {e}")
        return 3


# ==================== INTERACTIVE MENU ====================

def display_menu():
    """Display the interactive menu"""
    print(f"\n{Colors.BLUE}{'='*60}{Colors.RESET}")
    print(f"{Colors.BLUE}  TERMINAL TO-DO APP{Colors.RESET}")
    print(f"{Colors.BLUE}{'='*60}{Colors.RESET}\n")

    print(f"{Colors.GREEN}1.{Colors.RESET} Add a new task")
    print(f"{Colors.GREEN}2.{Colors.RESET} List all tasks")
    print(f"{Colors.GREEN}3.{Colors.RESET} List pending tasks")
    print(f"{Colors.GREEN}4.{Colors.RESET} List completed tasks")
    print(f"{Colors.GREEN}5.{Colors.RESET} Update a task")
    print(f"{Colors.GREEN}6.{Colors.RESET} Toggle task status (pending ↔ done)")
    print(f"{Colors.GREEN}7.{Colors.RESET} Delete a task")
    print(f"{Colors.GREEN}8.{Colors.RESET} Exit\n")

    print(f"{Colors.DIM}Commands also available:{Colors.RESET}")
    print(f"  python todo.py add \"description\"")
    print(f"  python todo.py list [--status pending|done|all]")
    print(f"  python todo.py update <id> [--description \"text\"] [--status pending|done]")
    print(f"  python todo.py delete <id>")
    print(f"{Colors.BLUE}{'='*60}{Colors.RESET}\n")


def get_choice(prompt: str, options: List[str]) -> str:
    """Get and validate user choice"""
    while True:
        choice = input(prompt).strip().lower()
        if choice in options:
            return choice
        error(f"Invalid choice. Please choose from: {', '.join(options)}")


def interactive_add(task_service: TaskService):
    """Interactive add task"""
    print(f"\n{Colors.YELLOW}➤ Add a new task{Colors.RESET}")
    description = input("  Enter task description: ").strip()

    if not description:
        error("Description cannot be empty")
        return

    try:
        task = task_service.add_task(description)
        success(f"Task added successfully (ID: {task.id})")
    except ValidationError as e:
        error(e.message)


def interactive_list(task_service: TaskService, status_filter: Optional[TaskStatus] = None):
    """Interactive list tasks"""
    try:
        tasks = task_service.list_tasks(status_filter)

        if not tasks:
            info('No tasks found.')
            return

        filter_text = f" [{status_filter}]" if status_filter else ""
        print(f"\nTask List{filter_text} ({len(tasks)} task{'s' if len(tasks) > 1 else ''})")
        print('')
        print('ID  Status  Description              Created')
        print('─────────────────────────────────────────────')

        for task in tasks:
            icon = '✓' if task.status == 'done' else '◐'
            print(f"{task.id}   {icon}     {task.description}  {format_relative(task.created_at)}")

        print('')

    except Exception as e:
        warning(f"Error: {e}")


def interactive_update(task_service: TaskService):
    """Interactive update task"""
    print(f"\n{Colors.YELLOW}➤ Update a task{Colors.RESET}")

    try:
        task_id_str = input("  Enter task ID: ").strip()
        if not task_id_str.isdigit():
            error("ID must be a positive integer")
            return

        task_id = int(task_id_str)
        task = task_service.get_task_by_id(task_id)

        print(f"\n  Current task:")
        print(f"    Description: {task.description}")
        print(f"    Status: {task.status}")

        print(f"\n  What would you like to update?")
        print(f"    1. Description")
        print(f"    2. Status")
        print(f"    3. Both")

        choice = get_choice("  Choose (1-3): ", ['1', '2', '3'])

        new_description = None
        new_status = None

        if choice in ['1', '3']:
            new_description = input("  Enter new description: ").strip()
            if not new_description:
                error("Description cannot be empty")
                return

        if choice in ['2', '3']:
            status_choice = get_choice("  Choose new status (1=Pending, 2=Done): ", ['1', '2'])
            new_status = 'pending' if status_choice == '1' else 'done'

        updated_task = task_service.update_task(task_id, new_description, new_status)
        success(f"Task updated successfully (ID: {updated_task.id})")

    except ValidationError as e:
        error(e.message)


def interactive_toggle(task_service: TaskService):
    """Interactive toggle task status"""
    print(f"\n{Colors.YELLOW}➤ Toggle task status{Colors.RESET}")

    try:
        task_id_str = input("  Enter task ID: ").strip()
        if not task_id_str.isdigit():
            error("ID must be a positive integer")
            return

        task_id = int(task_id_str)
        task = task_service.get_task_by_id(task_id)

        print(f"\n  Current status: {task.status}")
        new_status = 'done' if task.status == 'pending' else 'pending'
        print(f"  New status: {new_status}")

        confirm = input(f"\n  Toggle to '{new_status}'? (y/n): ").strip().lower()
        if confirm != 'y':
            info("Cancelled")
            return

        updated_task = task_service.toggle_task_status(task_id)
        success(f"Task status toggled successfully (ID: {updated_task.id})")

    except ValidationError as e:
        error(e.message)


def interactive_delete(task_service: TaskService):
    """Interactive delete task"""
    print(f"\n{Colors.YELLOW}➤ Delete a task{Colors.RESET}")

    try:
        task_id_str = input("  Enter task ID: ").strip()
        if not task_id_str.isdigit():
            error("ID must be a positive integer")
            return

        task_id = int(task_id_str)
        task = task_service.get_task_by_id(task_id)

        print(f"\n  Task to delete:")
        print(f"    ID: {task.id}")
        print(f"    Description: {task.description}")
        print(f"    Status: {task.status}")

        confirm = input(f"\n  Are you sure you want to delete this task? (y/n): ").strip().lower()
        if confirm != 'y':
            info("Task not deleted")
            return

        task_service.delete_task(task_id)
        success(f"Task deleted successfully (ID: {task_id})")

    except ValidationError as e:
        error(e.message)


def interactive_mode():
    """Run the app in interactive mode"""
    data_path = get_data_path()
    storage = StorageService(data_path)
    task_service = TaskService(storage)

    while True:
        display_menu()
        choice = input(f"{Colors.GREEN}Choose an option (1-8):{Colors.RESET} ").strip()

        if choice == '1':
            interactive_add(task_service)
        elif choice == '2':
            interactive_list(task_service)
        elif choice == '3':
            interactive_list(task_service, 'pending')
        elif choice == '4':
            interactive_list(task_service, 'done')
        elif choice == '5':
            interactive_update(task_service)
        elif choice == '6':
            interactive_toggle(task_service)
        elif choice == '7':
            interactive_delete(task_service)
        elif choice == '8':
            print(f"\n{Colors.BLUE}Goodbye! 👋{Colors.RESET}\n")
            sys.exit(0)
        else:
            error(f"Invalid choice. Please enter a number between 1 and 8.")

        input(f"\n{Colors.DIM}Press Enter to continue...{Colors.RESET}")


# ==================== MAIN ====================

def main():
    parser = argparse.ArgumentParser(
        prog='todo',
        description='Terminal To-Do CLI - A minimal task management app'
    )
    parser.add_argument('--version', action='version', version='%(prog)s 1.0.0')

    subparsers = parser.add_subparsers(dest='command', help='Available commands')

    # Add command
    add_parser = subparsers.add_parser('add', help='Add a new task')
    add_parser.add_argument('description', help='Task description')
    add_parser.add_argument('-a', '--alias', help='Alias for add')
    add_parser.set_defaults(func=cmd_add)

    # List command
    list_parser = subparsers.add_parser('list', help='List tasks', aliases=['ls'])
    list_parser.add_argument('--status', choices=['pending', 'done', 'all'],
                             default='all', help='Filter by status')
    list_parser.set_defaults(func=cmd_list)

    # Update command
    update_parser = subparsers.add_parser('update', help='Update a task', aliases=['u'])
    update_parser.add_argument('id', type=int, help='Task ID')
    update_parser.add_argument('--description', help='New task description')
    update_parser.add_argument('--status', choices=['pending', 'done'], help='New status')
    update_parser.set_defaults(func=cmd_update)

    # Delete command
    delete_parser = subparsers.add_parser('delete', help='Delete a task', aliases=['rm'])
    delete_parser.add_argument('id', type=int, help='Task ID')
    delete_parser.set_defaults(func=cmd_delete)

    # Parse arguments
    args = parser.parse_args()

    # If no command provided, run interactive mode
    if not args.command:
        interactive_mode()
    else:
        # Execute command
        exit_code = args.func(args)
        sys.exit(exit_code)


if __name__ == '__main__':
    main()
