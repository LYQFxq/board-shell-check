"""Guard the default desktop route as well as both offline command families."""
from contextlib import redirect_stdout, redirect_stderr
import io
import sys
import unittest
from unittest.mock import patch

import run


class DesktopDispatch(unittest.TestCase):
    def test_desktop_and_project_inputs_reach_the_normal_handler(self):
        for argv in ([], ["local.bscproj"]):
            with self.subTest(argv=argv), patch.object(sys, "argv", ["run.py", *argv]), \
                    patch.object(run, "execute") as handler, redirect_stdout(io.StringIO()), \
                    redirect_stderr(io.StringIO()):
                run.main()
                handler.assert_called_once()

    def test_plan_and_field_do_not_take_over_the_desktop_entry(self):
        for name in ("plan", "field"):
            with self.subTest(name=name), patch.object(sys, "argv", ["run.py", name, "--help"]), \
                    patch(f"board_shell.{name}_cli.main", return_value=0) as cli, \
                    patch.object(run, "execute") as handler, redirect_stdout(io.StringIO()), \
                    redirect_stderr(io.StringIO()):
                self.assertEqual(run.main(), 0)
                cli.assert_called_once_with(["--help"])
                handler.assert_not_called()
