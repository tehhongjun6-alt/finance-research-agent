"""Collect all tools. To add a data source: create a new file, then add one line here."""  # 汇总所有工具。加新的数据源：新建一个文件，然后在这里加一行。
from . import bnm, fred, sec, sec_reader, stocks

TOOLS = bnm.TOOLS + fred.TOOLS + sec.TOOLS + sec_reader.TOOLS + stocks.TOOLS

TOOL_FUNCTIONS = {
    **bnm.TOOL_FUNCTIONS,
    **fred.TOOL_FUNCTIONS,
    **sec.TOOL_FUNCTIONS,
    **sec_reader.TOOL_FUNCTIONS,
    **stocks.TOOL_FUNCTIONS,
}

# Safety check: tool spec names and function table names must match one to one / 防呆：说明书和函数表的名字必须一一对应
_schema_names = {t["function"]["name"] for t in TOOLS}
assert _schema_names == set(TOOL_FUNCTIONS), (
    f"TOOLS 和 TOOL_FUNCTIONS 对不上: {_schema_names ^ set(TOOL_FUNCTIONS)}"
)