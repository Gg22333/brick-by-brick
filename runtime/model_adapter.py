class ModelAdapter:
    name = "base"

    def get_capabilities(self):
        return {"streaming": False, "cancel": False, "token_api": False}

    def count_tokens(self, messages):
        total_chars = sum(len(m.get("content", "")) for m in messages)
        return max(1, total_chars // 4)

    def generate(self, context_package):
        raise NotImplementedError

    def cancel(self, task_id):
        return False

class MockAdapter(ModelAdapter):
    name = "mock-deterministic"

    def generate(self, context_package):
        active = context_package.get("ACTIVE", "")
        return f"[MOCK_OUTPUT] executed slice ({len(active)} chars)"
