"""Jinja2 environment for rendering templates without a Request object."""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader

_env = Environment(
    loader=FileSystemLoader(str(Path(__file__).parent.parent / "templates")),
    autoescape=True,
)


def render(name: str, **context) -> str:
    return _env.get_template(name).render(**context)
