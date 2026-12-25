def accepted_cost(quotes):
    """For every approval, use the saved supplier selection rather than the first price."""
    selected = [cost for _, cost, chosen in quotes if chosen]
    return selected[0] if len(selected) == 1 else None
