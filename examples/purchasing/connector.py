"""An offline, read-only second product. It never imports another environment."""

from live.connectors import Capability, Connector, Tool, Unavailable
from live.sources import select_rows


class Purchasing(Connector):
    id = "training"
    environment = "fixture"
    label = "Purchasing training"
    default = True
    offline = True
    target_hint = "Order 104 or 205"
    guidance = "Orders have one or more supplier quotes. Check the saved selection before drawing conclusions."
    capabilities = {
        "quotes": Capability("Supplier quotes", "Read the training order's saved quotes.", True),
    }
    tools = (
        Tool("get_quotes", "quotes", "Read saved quotes, currency and selected state."),
        Tool(
            "query_quotes",
            "quotes",
            "SQLite SELECT over quotes(supplier, cents, selected).",
            {"query": {"type": "string", "maxLength": 800}},
            ("query",),
            kind="database",
        ),
    )
    orders = {
        "104": [["Cedar", 2600, 0], ["Oak", 2450, 1]],
        "205": [["Birch", 1200, 1]],
    }

    def bind(self, location):
        if not location:
            return {}
        if location not in self.orders:
            raise Unavailable("Use order 104 or 205.")
        return {"id": location, "label": "Order " + location, "location": location}

    async def snapshot(self, target, groups):
        return {"build": "training-1", "order": target.get("id")}

    async def inspect(self, tool, args, target):
        rows = self.orders[target["id"]]
        table = {"columns": ["supplier", "cents", "selected"], "rows": rows}
        if tool == "get_quotes":
            return {"currency": "EUR", **table}
        if tool == "query_quotes":
            return select_rows({"quotes": table}, args["query"])
        raise Unavailable("Unsupported read.")


def connectors(manifest, product):
    if product != "Purchasing":
        raise ValueError("Choose the purchasing training manifest.")
    return [Purchasing()]
