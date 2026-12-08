"""Parse one explicitly selected local MCP deployment for the native HOST CLI."""
from .api import PluginError
from .catalog import BoundPlugin, PluginCatalog
from .mcp import MCPToolBinding, mcp_plugin
from .mcp_contracts import SelectedTool
from .mcp_stdio import StdioDeployment

SCHEMA = "rpnh/local_mcp_selection/v1"
_FIELDS = {"schema_version", "mode", "name", "plugin_version", "binding_revision",
           "catalog_revision", "deployment", "tools"}
_DEPLOYMENT_FIELDS = {"command", "args", "cwd", "max_frame_bytes", "max_catalog_bytes",
                      "max_result_bytes"}
_TOOL_FIELDS = {"alias", "descriptor", "declaration_revision", "effect", "timeout_seconds"}


def selection_catalog(document):
    """Build an inert exact v2 catalog; never spawn or auto-select server output."""
    if (not isinstance(document, dict) or set(document) != _FIELDS
            or document["schema_version"] != SCHEMA or document["mode"] != "selected_tools"):
        raise PluginError("an explicit local MCP selected_tools document is required")
    selected = document["deployment"]
    if (not isinstance(selected, dict) or "command" not in selected
            or set(selected) - _DEPLOYMENT_FIELDS):
        raise PluginError("invalid local MCP deployment fields")
    args = selected.get("args", [])
    if not isinstance(args, list):
        raise PluginError("MCP deployment arguments must be a JSON array")
    deployment = StdioDeployment(**{**selected, "args": tuple(args)})

    rows = document["tools"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 128:
        raise PluginError("explicitly select 1–128 MCP tools")
    tools = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != _TOOL_FIELDS:
            raise PluginError("selected MCP tool requires exact descriptor, revision, effect and timeout")
        tools.append(MCPToolBinding(
            selection=SelectedTool(row["alias"], row["descriptor"]),
            declaration_revision=row["declaration_revision"], effect=row["effect"],
            timeout_seconds=row["timeout_seconds"]))
    definition, config = mcp_plugin(name=document["name"],
        plugin_version=document["plugin_version"], deployment=deployment, tools=tuple(tools))
    return PluginCatalog((BoundPlugin(definition, config, (), document["binding_revision"]),),
                         catalog_revision=document["catalog_revision"])
