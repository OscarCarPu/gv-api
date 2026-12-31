class NotFoundError(Exception):
    def __init__(self) -> None:
        super().__init__("habit not found")


class InvalidError(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(detail)
