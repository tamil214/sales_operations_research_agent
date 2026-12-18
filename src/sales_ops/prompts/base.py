"""Versioned, templated prompt library for Sales Ops Research.

Prompts are first-class, versioned assets — not strings buried in code.
Each :class:`Prompt` has a stable ``id``, a ``version``, and a template with
``{placeholder}`` fields. ``render`` validates that every placeholder is
supplied, so a prompt change is explicit and reviewable.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Prompt:
    """A versioned prompt template."""

    id: str
    version: str
    template: str
    description: str = ""
    variables: tuple[str, ...] = field(default=())

    def render(self, **kwargs: object) -> str:
        """Render the template, requiring every ``{placeholder}`` to be supplied."""
        import string

        formatter = string.Formatter()
        fields = {name for _, name, _, _ in formatter.parse(self.template) if name}
        missing = fields - set(kwargs)
        if missing:
            msg = f"prompt {self.id}@{self.version} missing variables: {sorted(missing)}"
            raise KeyError(msg)
        extra = set(kwargs) - fields
        if extra:
            msg = f"prompt {self.id}@{self.version} got unused variables: {sorted(extra)}"
            raise KeyError(msg)
        return self.template.format(**kwargs)


# Registry: prompt id -> list of versions (newest last).
_REGISTRY: dict[str, list[Prompt]] = {}


def register(prompt: Prompt) -> Prompt:
    """Register a prompt version; returns it for convenient module-level use."""
    _REGISTRY.setdefault(prompt.id, []).append(prompt)
    return prompt


def get_prompt(prompt_id: str, version: str | None = None) -> Prompt:
    """Return a prompt by id (latest version) or a specific version."""
    versions = _REGISTRY.get(prompt_id)
    if not versions:
        msg = f"unknown prompt id: {prompt_id!r}"
        raise KeyError(msg)
    if version is None:
        return versions[-1]
    for prompt in versions:
        if prompt.version == version:
            return prompt
    msg = f"prompt {prompt_id!r} has no version {version!r}"
    raise KeyError(msg)


def list_prompts() -> list[Prompt]:
    """Return the latest version of every registered prompt."""
    return [versions[-1] for versions in _REGISTRY.values()]
