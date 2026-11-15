"""Errors with messages written for end users."""


class ToolError(Exception):
    """Base class: the message is safe to show directly to the user."""


class ProjectError(ToolError):
    pass


class EngineError(ToolError):
    pass


class BlenderError(ToolError):
    pass


class PipelineError(ToolError):
    pass


class Cancelled(ToolError):
    pass
