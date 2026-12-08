class RemoteError(Exception):
    """Lỗi có mã, truyền nguyên vẹn qua WebSocket tới hub/MCP."""

    def __init__(self, code: str, msg: str = ""):
        super().__init__(f"{code}: {msg}")
        self.code = code
        self.msg = msg

    def to_dict(self):
        return {"code": self.code, "msg": self.msg}
