from src.logic.yaml_config import layer_target


def has_return_path(layers: dict, destination: int, editing: str) -> bool:
    """Can unconditional TO keys get back to Default after this edit?

    MO and LT only hold a layer. The binding being replaced would lead
    back to destination, so following its old target would be misleading.
    """
    pending = [destination]
    seen: set[int] = set()
    while pending:
        layer = pending.pop()
        if layer == 0:
            return True
        if layer in seen:
            continue
        seen.add(layer)
        for key, binding in layers.get(layer, {}).items():
            if binding.get('type') != 'layer|TO' or f'{layer}:{key}' == editing:
                continue
            if binding.get('if') or binding.get('app'):
                continue
            target = layer_target(binding['type'], binding.get('data'))
            if target is not None:
                pending.append(target)
    return False
