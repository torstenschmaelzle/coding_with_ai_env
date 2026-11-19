"""State machine diagrams (A10): one per `StateMachine`; guards show the business rule ID (Lakeside rule 1)."""

# implements: ENV-20

from env.artefacts.model import ProjectModel, StateMachine

from .common import alias, color, link, text, wrap


def render_state_machine(model: ProjectModel, sm: StateMachine, highlight_ids=frozenset()) -> str:
    body = ["hide empty description"]
    for s in sm.states:
        body.append(f'state "{text(s.name)}" as {alias(s.id)} [[#{s.id}]]{color(s.id, highlight_ids)}')
    body.append(f"[*] --> {alias(sm.initial)}")
    ops = {o.id: o.name for o in model.classes[sm.context_class].operations} if sm.context_class in model.classes else {}
    for t in sm.transitions:
        label = t.trigger
        if t.guard_rule:
            rule = model.rules.get(t.guard_rule)
            label += f" [{t.guard_rule}{': ' + rule.name if rule else ''}]"
        if t.effect_op in ops:
            label += f" / {ops[t.effect_op]}()"
        body.append(f"{alias(t.source)} --> {alias(t.target)}" + (f" : {link(t.id, label)}" if label.strip() else ""))
    body += [f"{alias(f)} --> [*]" for f in sm.finals]
    cls = model.classes.get(sm.context_class)
    return wrap(f"{sm.name}" + (f" ({cls.name})" if cls else ""), body)
