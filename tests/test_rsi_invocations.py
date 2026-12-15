from __future__ import annotations

import json
import unittest

from super_memory.rsi_invocations import shell_runs_auto, tool_runs_auto


class LearningInvocationTest(unittest.TestCase):
    def test_shell_learning_entrypoints_are_recognized(self) -> None:
        commands = [
            "super-rsi auto", "/workspace/.venv/bin/super-rsi auto --json",
            "super-rsi --home '/tmp/learning state' auto", "super-rsi --home=/tmp/state auto",
            "super-rsi --codex-sessions /tmp/sessions --kimi-home /tmp/kimi auto",
            "RSI_TEST=value super-rsi auto", "env RSI_TEST=value super-rsi auto",
            "env -u OLD_VAR super-rsi auto", "command super-rsi auto", "command -- super-rsi auto",
            "cd /workspace && .venv/bin/super-rsi auto", "echo ready; super-rsi auto",
            "echo ready # comment\nsuper-rsi auto", "(super-rsi auto) > /tmp/results",
            "bash -lc 'super-rsi auto'", 'zsh -c "super-rsi auto --json"',
            "python -m super_rsi.cli auto", "/workspace/.venv/bin/python3 -u -m super_rsi.cli --home /tmp/state auto",
            "python - <<'PY'\nprint('example')\nPY\nsuper-rsi auto",
            "super-rsi \\\n auto", "RSI_TEST='hello world' super-rsi auto",
            'RSI_TEST="hello world" super-rsi auto',
        ]
        for command in commands:
            with self.subTest(command=command):
                self.assertTrue(shell_runs_auto(command))

    def test_discussion_queries_and_script_content_are_not_execution(self) -> None:
        commands = [
            'echo "super-rsi auto"', 'printf "%s\\n" "super-rsi auto"',
            "rg 'super-rsi auto' README.md", "cat README.md # super-rsi auto",
            "# super-rsi auto\necho ready", "super-rsi recall --query auto",
            "super-rsi --home auto status", "super-rsi --version auto",
            "super-rsi next", "other-cli auto", "command -v super-rsi auto",
            "python -c 'print(\"super-rsi auto\")'", "python -m another.cli auto",
            "python - <<'PY'\nprint('super-rsi auto')\nPY",
            "cat <<'EOF'\nsuper-rsi auto\nEOF", "bash -lc 'echo super-rsi auto'",
            "cat <<-EOF\n\tsuper-rsi auto\n\tEOF", "echo '<<EOF'\necho 'super-rsi auto'",
            'echo "super-rsi auto; other-command"',
            'echo ";" super-rsi auto', 'printf "%s " "&&" super-rsi auto',
            "echo \\; super-rsi auto", 'printf "%s " \\&\\& super-rsi auto',
            "python script.py -m super_rsi.cli auto", "python -c 'print(1)' -m super_rsi.cli auto",
            "env --help super-rsi auto", "env --version super-rsi auto", "bash --help -c 'super-rsi auto'",
            "echo '<<' EOF\necho ready", "'super-rsi\\\n' auto",
        ]
        for command in commands:
            with self.subTest(command=command):
                self.assertFalse(shell_runs_auto(command))

    def test_tool_arguments_and_javascript_wrapped_shell_calls(self) -> None:
        for name, arguments in (
            ("exec_command", json.dumps({"cmd": "super-rsi auto"})),
            ("functions.exec_command", {"cmd": "/workspace/.venv/bin/super-rsi --home /tmp/state auto"}),
            ("Shell", {"command": "super-rsi auto"}),
            ("exec", {"cmd": ["bash", "-lc", "super-rsi auto"]}),
            ("functions.exec", 'text(await tools.exec_command({cmd:"super-rsi auto",max_output_tokens:100}));'),
            ("exec", "await tools.exec_command({cmd: 'super-rsi auto'});"),
            ("exec", "await Promise.allSettled([tools.exec_command({cmd: `super-rsi auto`})]);"),
            ("exec", 'await tools.exec_command({cmd:"echo ready\\nsuper-rsi auto"});'),
            ("exec", 'async function run(){ await tools.exec_command({cmd:"super-rsi auto"}); } await run();'),
            ("exec", 'const run=async()=>tools.exec_command({cmd:"super-rsi auto"}); await run();'),
            ("exec", 'const cmd="super-rsi auto"; await tools.exec_command({cmd:cmd});'),
            ("exec", 'const cmd="super-rsi auto"; await tools.exec_command({cmd});'),
            ("exec", 'const bin="super-rsi"; const cmd=bin+" auto"; await tools.exec_command({cmd});'),
            ("exec", 'const ratio=1/2; await tools.exec_command({cmd:"super-rsi auto"}); const x=3/4;'),
            ("exec", 'async function run(cmd){await tools.exec_command({cmd});} await run("super-rsi auto");'),
            ("exec", 'const cmd="super-rsi auto"; async function run(){await tools.exec_command({cmd});} {const cmd="echo example"; await run();}'),
        ):
            with self.subTest(name=name, arguments=arguments):
                self.assertTrue(tool_runs_auto(name, arguments))
        for name, arguments in (
            ("send_message", {"message": "super-rsi auto"}),
            ("read_file", {"cmd": "super-rsi auto"}),
            ("exec_command", {"cmd": 'echo "super-rsi auto"'}),
            ("exec", 'const example="tools.exec_command({cmd:\\"super-rsi auto\\"})";'),
            ("exec", '// tools.exec_command({cmd:"super-rsi auto"});\ntext("example");'),
            ("exec", '/* tools.exec_command({cmd:"super-rsi auto"}); */ text("example");'),
            ("exec", 'await tools.exec_command({cmd:"rg super-rsi README.md",justification:"super-rsi auto"});'),
            ("exec", 'text({cmd:"super-rsi auto"});'),
            ("exec", 'function example(){ tools.exec_command({cmd:"super-rsi auto"}); } text("done");'),
            ("exec", 'const example=()=>tools.exec_command({cmd:"super-rsi auto"}); text("done");'),
            ("exec", 'const example=async()=>{ await tools.exec_command({cmd:"super-rsi auto"}); }; text("done");'),
            ("exec", 'const pattern=/tools.exec_command({cmd:"super-rsi auto"})/; text(pattern.source);'),
            ("exec", 'other.tools.exec_command({cmd:"super-rsi auto"});'),
            ("exec", 'const cmd="echo example"; {const cmd="super-rsi auto";} await tools.exec_command({cmd});'),
            ("exec", 'const cmd="super-rsi auto"; async function run(cmd){await tools.exec_command({cmd});} await run("echo example");'),
            ("exec", 'const cmd="echo example"; async function run(){await tools.exec_command({cmd});} {const cmd="super-rsi auto"; await run();}'),
        ):
            with self.subTest(name=name, arguments=arguments):
                self.assertFalse(tool_runs_auto(name, arguments))
