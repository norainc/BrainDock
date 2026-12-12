"""稳定业务错误；消息不得包含知识原文或凭据。"""


class KCEError(Exception):
    EXIT_CODES = {"INVALID_ARGUMENT": 2, "FORBIDDEN": 3, "NOT_FOUND": 3,
                  "CONFLICT": 4, "STALE_INDEX": 5, "UNAVAILABLE": 5,
                  "BUDGET_EXCEEDED": 6, "UNSUPPORTED": 2, "APPROVAL_REQUIRED": 3}

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.exit_code = self.EXIT_CODES[code]
