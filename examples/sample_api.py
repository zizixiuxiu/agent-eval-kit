from __future__ import annotations

from typing import Any


class MiniApp:
    def get(self, path: str) -> Any:
        return lambda fn: fn

    def post(self, path: str) -> Any:
        return lambda fn: fn

    def delete(self, path: str) -> Any:
        return lambda fn: fn


app = MiniApp()


@app.get("/api/health")
def health() -> dict[str, bool]:
    return {"ok": True}


@app.post("/api/items/")
def create_item() -> dict[str, str]:
    return {"status": "created"}


@app.get("/api/items/<int:item_id>")
def get_item(item_id: int) -> dict[str, int]:
    return {"id": item_id}


@app.delete("/api/items/:item_id")
def delete_item(item_id: str) -> dict[str, str]:
    return {"deleted": item_id}
