# SPDX-License-Identifier: GPL-3.0-or-later
"""Non-execution, bounds, source preservation, and literal round trips."""

from contextlib import suppress
from importlib import import_module

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dcsctl.core import lua_data as lua
from dcsctl.core.errors import InvalidInputError


def test_integral_float_literal_is_normalized() -> None:
    assert type(lua.parse("return {value=1.0}").value["value"]) is int


@pytest.mark.parametrize("word", sorted(lua.RESERVED))
def test_reserved_words_match_lua51_grammar(word: str) -> None:
    # Compile synthetic fixtures only; never execute a configuration file.
    runtime = import_module("lupa.lua51").LuaRuntime(unpack_returned_tuples=True)
    compile_lua = runtime.eval("function(source) return loadstring(source) ~= nil end")
    for source in (f"return {{{word}=1}}", f"local {word} = {{}}; return {word}"):
        assert not compile_lua(source)
        with pytest.raises(InvalidInputError):
            lua.parse(source)
    quoted = f'return {{["{word}"]=1}}'
    assert compile_lua(quoted)
    assert lua.parse(quoted).value == {word: 1}


def test_writer_refuses_reserved_key_literal() -> None:
    with pytest.raises(InvalidInputError, match="Reserved"):
        lua.parse("return {keyDiffs={}}").table_edit(
            ("keyDiffs", "d1"), "insert", '{added={{key="JOY_BTN3"}},end=1}'
        )


def test_literal_document_and_minimal_scalar_edit() -> None:
    source = (
        'local diff = { -- retained\r\n ["axis"] = {[1]={filter={deadzone=0.02,'
        ' invert=true}}}, unknown="keep" }; return diff;'
    )
    doc = lua.parse(source)
    path = ("axis", 1, "filter", "deadzone")
    changed = doc.scalar_edit(path, 0.05)
    assert changed == source.replace("deadzone=0.02", "deadzone=0.05")
    assert lua.parse(changed).value["unknown"] == "keep"


@given(
    st.one_of(
        st.none(),
        st.booleans(),
        st.integers(-100000, 100000),
        st.floats(-1e10, 1e10, allow_nan=False, allow_infinity=False),
        st.text(alphabet=st.characters(min_codepoint=32, exclude_categories=["Cs"]), max_size=100),
    )
)
def test_scalar_round_trip(value: str | int | float | bool | None) -> None:
    assert lua.parse("return {value=" + lua.scalar(value) + "}").value["value"] == value


def test_tables_numeric_forms_and_string_escapes() -> None:
    doc = lua.parse(
        r"""return {"first"; [3]='a\n\t\r\065'; hex=0xff;small=.5; exp=1e-2;nilval=nil;no=false;}"""
    )
    assert doc.value == {
        1: "first",
        3: "a\n\t\rA",
        "hex": 255,
        "small": 0.5,
        "exp": 0.01,
        "nilval": None,
        "no": False,
    }
    assert lua.parse('return {s="é\\\\\\""}').value["s"] == 'é\\"'


@pytest.mark.parametrize(
    "source",
    [
        'os.execute("anything")',
        "return {a=function() end}",
        "return setmetatable({}, {})",
        "return {a=1+2}",
        'return {a=require("x")}',
        'return {a=loadstring("x")}',
        "return {a=1,a=2}",
        "return {[true]=1}",
        "return {a=1 b=2}",
        "return {a=",
        "return 1",
        "local 1 = {}; return diff",
        'return {} print("x")',
        "return {a=1e999}",
        "return {a=0x" + "f" * 100 + "}",
        r'return {a="\999"}',
        r'return {a="\u1234"}',
        'return {a="line\nnext"}',
        "return {a=[[long]]}",
    ],
)
def test_unsupported_or_hostile_syntax_is_refused(source: str) -> None:
    with pytest.raises(InvalidInputError):
        lua.parse(source)


def test_size_depth_and_token_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(InvalidInputError, match="nesting"):
        lua.parse("return " + "{" * 66 + "}" * 66)
    monkeypatch.setattr(lua, "MAX_BYTES", 10)
    with pytest.raises(InvalidInputError, match="size"):
        lua.parse("return {long=1}")
    monkeypatch.setattr(lua, "MAX_BYTES", 1000)
    monkeypatch.setattr(lua, "MAX_TOKENS", 2)
    with pytest.raises(InvalidInputError, match="tokens"):
        lua.parse("return {}")


@pytest.mark.parametrize("path", [(), ("missing",), ("table",)])
def test_edit_refuses_missing_or_table_target(path: lua.DataPath) -> None:
    with pytest.raises(InvalidInputError):
        lua.parse("return {table={}, x=1}").scalar_edit(path, 2)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), "\0"])
def test_serializer_rejects_unsupported_values(value: float | str) -> None:
    with pytest.raises(InvalidInputError):
        lua.scalar(value)


@given(st.text(max_size=500))
def test_arbitrary_text_cannot_execute_or_crash(source: str) -> None:
    with suppress(InvalidInputError):
        lua.parse(source)
