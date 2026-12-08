"""Optional terminal host adapter, active only during hooked Basic input."""
import asyncio
import sqlite3

from prompt_toolkit import PromptSession
from prompt_toolkit.application import in_terminal
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.formatted_text import ANSI
from prompt_toolkit.history import InMemoryHistory


class BasicCompleter(Completer):
    def __init__(self, candidates):
        self.candidates = candidates

    def get_completions(self, document, complete_event):
        preceding = document.text_before_cursor
        prefix = preceding.split()[-1] if preceding and not preceding[-1].isspace() else ""
        for candidate in self.candidates(preceding, preceding.lstrip() == prefix):
            if candidate.startswith(prefix):
                yield Completion(candidate, start_position=-len(prefix))


def read_line(prompt, observer, readline, candidates):
    # Keep the same in-memory history when switching back to readline.
    history = InMemoryHistory()
    size = 0
    if readline is not None:
        size = readline.get_current_history_length()
        for index in range(1, size + 1):
            history.append_string(readline.get_history_item(index) or "")

    async def read():
        terminal = PromptSession(history=history, completer=BasicCompleter(candidates),
                                 complete_while_typing=False)

        async def notice_while_editing():
            while True:
                try:
                    notices = observer.poll_idle()
                except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
                    async with in_terminal():
                        print(f"Hook automatic read paused: {type(exc).__name__}. Use hooks poll or off.",
                              flush=True)
                    observer.pause_idle()
                    return
                if notices:
                    async with in_terminal():
                        for line in notices:
                            print(line, flush=True)
                        observer.ack_idle()
                await asyncio.sleep(0.5)

        return await terminal.prompt_async(ANSI(prompt.replace("\x01", "").replace("\x02", "")),
            pre_run=lambda: terminal.app.create_background_task(notice_while_editing()))

    line = asyncio.run(read())
    if readline is not None and line and (not size or readline.get_history_item(size) != line):
        readline.add_history(line)
    return line
