import threading

# Loading a SentenceTransformer takes seconds and hundreds of MB, so each model
# is loaded once per process and shared by every request.
_models: dict[str, object] = {}
_models_lock = threading.Lock()


def _load_model(model_name: str):
    model = _models.get(model_name)
    if model is None:
        with _models_lock:
            model = _models.get(model_name)
            if model is None:
                from sentence_transformers import SentenceTransformer
                model = _models[model_name] = SentenceTransformer(model_name)
    return model


class LocalEmbedder:
    def __init__(self, model_name: str):
        self.model_name = model_name

    @property
    def model(self):
        return _load_model(self.model_name)

    @property
    def dimension(self) -> int:
        return int(self.model.get_sentence_embedding_dimension())

    def token_counts(self, words: list[str]) -> list[int]:
        """Model tokens per word. The tokenizer splits on whitespace first, so
        these add up to the length of the joined text."""
        encoded = self.model.tokenizer(words, add_special_tokens=False, truncation=False, verbose=False)
        return [len(ids) for ids in encoded["input_ids"]]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self.model.encode(texts, normalize_embeddings=True).tolist()
