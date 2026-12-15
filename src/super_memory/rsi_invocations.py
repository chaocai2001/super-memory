"""Recognize learning commands in shell tool arguments without executing them."""
from __future__ import annotations

import ast
import io
import json
import re
import shlex
from pathlib import Path

SHELL_TOOLS = frozenset({"exec_command", "shell", "bash", "run_shell_command"})
JS_LITERALS = r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`"
JS_TOKENS = re.compile(JS_LITERALS + r"|/(?:\\.|[^/\\\n])+/[dgimsuvy]*|[\w$]+|[^\s]", re.DOTALL)
JS_BASIC_TOKENS = re.compile(JS_LITERALS + r"|[\w$]+|[^\s]", re.DOTALL)
SHELL_QUOTES = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"|(?:\\[;&|()<>])+", re.DOTALL)
SHELL_CONTINUATIONS = re.compile(r"'[^']*'|\\\r?\n", re.DOTALL)


def tool_runs_auto(name: str, arguments: str | dict) -> bool:
    name = name.rsplit(".", 1)[-1].lower()
    if isinstance(arguments, str):
        try:
            data = json.loads(arguments)
        except ValueError:
            data = arguments
    else:
        data = arguments
    if name == "exec" and isinstance(data, str):
        return any(shell_runs_auto(command) for command in _exec_commands(data))
    if name not in SHELL_TOOLS and name != "exec":
        return False
    if isinstance(data, dict):
        command = data.get("cmd", data.get("command", ""))
        if isinstance(command, list) and all(isinstance(item, str) for item in command):
            return _argv_runs_auto(command)
        return isinstance(command, str) and shell_runs_auto(command)
    return isinstance(data, str) and shell_runs_auto(data)


def _exec_commands(code: str):
    tokens = _javascript_tokens(code)
    yield from _active_exec_commands(tokens)


def _javascript_tokens(code: str) -> list[str]:
    tokens = []
    position = 0
    expression_start = {"=", "(", "[", "{", ",", ":", ";", "return", "!", "?", "+", "-", "*", "/", "%"}
    while position < len(code):
        if code[position].isspace():
            position += 1
            continue
        match = JS_TOKENS.match(code, position)
        token = match.group()
        if token.startswith(("//", "/*")):
            position = match.end()
            continue
        if token.startswith("/") and len(token) > 1 and tokens and tokens[-1] not in expression_start:
            match = JS_BASIC_TOKENS.match(code, position)
            token = match.group()
        tokens.append(token)
        position = match.end()
    return tokens


def _matching(tokens: list[str], start: int, opening: str, closing: str) -> int:
    depth = 0
    for index in range(start, len(tokens)):
        if tokens[index] == opening:
            depth += 1
        elif tokens[index] == closing:
            depth -= 1
            if depth == 0:
                return index
    return len(tokens) - 1


def _active_exec_commands(tokens: list[str], depth: int = 0, constants: dict | None = None):
    if depth > 4:
        return
    active = list(tokens)
    functions = {}
    index = 0
    while index < len(tokens) - 1:
        name = None
        parameters = []
        if tokens[index] == "function":
            if re.fullmatch(r"[\w$]+", tokens[index + 1]):
                name = tokens[index + 1]
            position = next((i for i in range(index + 1, len(tokens)) if tokens[i] == "("), len(tokens))
            if position == len(tokens):
                break
            close = _matching(tokens, position, "(", ")")
            parameters = [item for item in tokens[position + 1:close] if re.fullmatch(r"[\w$]+", item)]
            start = close + 1
        elif tokens[index:index + 2] == ["=", ">"]:
            start = index + 2
            if index and tokens[index - 1] == ")":
                position = index - 2
                while position >= 0 and tokens[position] != "(":
                    if re.fullmatch(r"[\w$]+", tokens[position]):
                        parameters.insert(0, tokens[position])
                    position -= 1
            elif index and re.fullmatch(r"[\w$]+", tokens[index - 1]):
                parameters = [tokens[index - 1]]
        else:
            index += 1
            continue
        if name is None:
            for position in range(index - 1, -1, -1):
                if tokens[position] in {";", "{", "}"}:
                    break
                if tokens[position] == "=" and position and re.fullmatch(r"[\w$]+", tokens[position - 1]):
                    name = tokens[position - 1]
                    break
        if start >= len(tokens):
            break
        if tokens[start] == "{":
            end = _matching(tokens, start, "{", "}")
            body = tokens[start + 1:end]
        else:
            end = start
            nesting = 0
            while end < len(tokens):
                if nesting == 0 and tokens[end] in {";", ",", ")", "]", "}"}:
                    break
                nesting += (tokens[end] in {"(", "[", "{"}) - (tokens[end] in {")", "]", "}"})
                end += 1
            body = tokens[start:end]
            end -= 1
        if name:
            functions[name] = body, parameters, index
        active[index:end + 1] = [""] * (end + 1 - index)
        index = end + 1
    constants = dict(constants or {})
    yield from _literal_exec_commands(active, constants)
    definitions = {item[2] for item in functions.values()}
    declaration_scopes = {index: dict(scope) for index, scope in _token_scopes(active, constants) if index in definitions}
    for index, scope in _token_scopes(active, constants):
        name = active[index]
        if name in functions and active[index + 1:index + 2] == ["("] and (index == 0 or active[index - 1] != "."):
            body, parameters, definition = functions[name]
            inherited = dict(declaration_scopes[definition])
            position = index + 2
            for parameter in parameters:
                inherited.pop(parameter, None)
                value, end = _string_expression(active, position, scope)
                if value is not None and active[end:end + 1] in ([","], [")"]):
                    inherited[parameter] = value
                position = end + 1
            yield from _active_exec_commands(body, depth + 1, inherited)


def _token_scopes(tokens: list[str], inherited: dict):
    scopes = [dict(inherited)]
    for index, token in enumerate(tokens):
        if token == "{":
            scopes.append(dict(scopes[-1]))
        elif token == "}" and len(scopes) > 1:
            scopes.pop()
        if token in {"const", "let", "var"} and tokens[index + 2:index + 3] == ["="]:
            name = tokens[index + 1]
            scopes[-1].pop(name, None)
            value, end = _string_expression(tokens, index + 3, scopes[-1])
            if token == "const" and value is not None and tokens[end:end + 1] in ([";"], [","]):
                scopes[-1][name] = value
        yield index, scopes[-1]


def _literal_exec_commands(tokens: list[str], constants: dict):
    for index, constants in _token_scopes(tokens, constants):
        if tokens[index:index + 5] != ["tools", ".", "exec_command", "(", "{"]:
            continue
        if index and tokens[index - 1] == ".":
            continue
        depth = 1
        for position in range(index + 5, len(tokens) - 2):
            token = tokens[position]
            if token in {"{", "[", "("}:
                depth += 1
            elif token in {"}", "]", ")"}:
                depth -= 1
                if depth == 0:
                    break
            if depth == 1 and token in {"cmd", '"cmd"', "'cmd'"} and tokens[position + 1] == ":":
                value, end = _string_expression(tokens, position + 2, constants)
                if value is not None and tokens[end:end + 1] in ([","], ["}"]):
                    yield value
            elif depth == 1 and token == "cmd" and tokens[position + 1] in {",", "}"} and "cmd" in constants:
                yield constants["cmd"]


def _string_expression(tokens: list[str], start: int, constants: dict) -> tuple[str | None, int]:
    value = ""
    position = start
    while position < len(tokens):
        part = constants.get(tokens[position], _js_string(tokens[position]))
        if part is None:
            return None, position
        value += part
        position += 1
        if tokens[position:position + 1] != ["+"]:
            return value, position
        position += 1
    return None, position


def _js_string(token: str) -> str | None:
    if token.startswith("`"):
        if "${" in token:
            return None
        body = token[1:-1].replace("\\`", "`").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
        token = '"' + body + '"'
    try:
        value = ast.literal_eval(token)
    except (SyntaxError, ValueError):
        return None
    return value if isinstance(value, str) else None


class _ShellInput(io.StringIO):
    def readline(self, size: int = -1) -> str:
        line = super().readline(size)
        if line.endswith("\n"):
            # shlex skips comments via readline; keep their command boundary.
            self.seek(self.tell() - 1)
        return line


class _QuotedOperator(str):
    pass


def _shell_tokens(command: str) -> list[str]:
    # Preserve quoted punctuation so printed ";" or "&&" is not a command boundary.
    quoted = {}
    def protect(match):
        words = shlex.split(match.group())
        if len(words) == 1 and words[0] and all(character in ";&|()<>\n" for character in words[0]):
            key = f"__rsi_quoted_operator_{len(quoted)}__"
            quoted[key] = _QuotedOperator(words[0])
            return key
        return match.group()
    command = SHELL_QUOTES.sub(protect, command)
    lexer = shlex.shlex(_ShellInput(command), posix=True, punctuation_chars=";&|()<>\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    return [quoted.get(token, token) for token in lexer]


def _without_heredocs(command: str) -> str:
    lines = []
    delimiters = []
    for line in command.splitlines(keepends=True):
        if delimiters:
            if line.strip() == delimiters[0]:
                delimiters.pop(0)
            continue
        lines.append(line)
        try:
            tokens = _shell_tokens(line)
        except ValueError:
            continue
        delimiters.extend(
            str(tokens[index + 1]).lstrip("-") for index, token in enumerate(tokens[:-1])
            if token == "<<" and not isinstance(token, _QuotedOperator)
        )
    return "".join(lines)


def shell_runs_auto(command: str, depth: int = 0) -> bool:
    if depth > 4:
        return False
    try:
        command = SHELL_CONTINUATIONS.sub(lambda match: match.group() if match.group().startswith("'") else "", command)
        tokens = _shell_tokens(_without_heredocs(command))
    except ValueError:
        return False
    argv = []
    for token in [*tokens, ";"]:
        if token and not isinstance(token, _QuotedOperator) and all(character in ";&|()\n" for character in token):
            if _argv_runs_auto(argv, depth):
                return True
            argv = []
        else:
            argv.append(str(token))
    return False


def _argv_runs_auto(argv: list[str], depth: int = 0) -> bool:
    argv = list(argv)
    while argv and re.match(r"^[A-Za-z_]\w*=", argv[0]):
        argv.pop(0)
    if not argv:
        return False
    executable = Path(argv.pop(0)).name
    if executable == "env":
        while argv and argv[0].startswith("-"):
            option = argv.pop(0)
            if option in {"-u", "--unset", "-C", "--chdir"} and argv:
                argv.pop(0)
            elif option not in {"-i", "--ignore-environment", "--"} and not option.startswith(("--unset=", "--chdir=")):
                return False
        return _argv_runs_auto(argv, depth + 1) if depth < 4 else False
    if executable == "command":
        if argv and argv[0] == "--":
            argv.pop(0)
        if depth >= 4 or not argv or argv[0].startswith("-"):
            return False
        return _argv_runs_auto(argv, depth + 1)
    if executable in {"sh", "bash", "zsh"}:
        for index, option in enumerate(argv[:-1]):
            if option in {"--help", "--version"}:
                return False
            if re.fullmatch(r"-[A-Za-z]+", option) and "c" in option[1:]:
                return shell_runs_auto(argv[index + 1], depth + 1)
        return False
    if re.fullmatch(r"python(?:\d+(?:\.\d+)?)?", executable):
        position = 0
        while position < len(argv) and argv[position] != "-m":
            option = argv[position]
            if not option.startswith("-") or option in {"-", "-c", "--help", "--version", "-V", "-h"}:
                return False
            position += 2 if option in {"-W", "-X"} else 1
        if argv[position + 1:position + 2] != ["super_rsi.cli"]:
            return False
        argv = argv[position + 2:]
    elif executable != "super-rsi":
        return False
    while argv:
        argument = argv.pop(0)
        if argument in {"--home", "--kimi-home", "--codex-sessions"}:
            if argv:
                argv.pop(0)
        elif any(argument.startswith(option + "=") for option in ("--home", "--kimi-home", "--codex-sessions")):
            continue
        else:
            return argument == "auto"
    return False
