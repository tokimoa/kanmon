"""Load only the selected application."""

import sys


def main():
    if sys.argv[1:2] == ["inventory"]:
        from .inventory.cli import run

        return run(sys.argv[2:])
    from .timetable.cli import main as timetable

    return timetable()


if __name__ == "__main__":
    main()
