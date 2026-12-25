import copy
import threading

# Loading a SentenceTransformer takes seconds and hundreds of MB, so each model
# is loaded once per process and shared by every request.
_models: dict[str, object] = {}
_counting_tokenizers: dict[str, object] = {}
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


def _load_counting_tokenizer(model_name: str):
    """A tokenizer of its own for counting. Truncation is a setting stored
    inside the tokenizer: switching it on the one the model uses makes any
    encoding that runs in another thread fail with "Already borrowed"."""
    tokenizer = _counting_tokenizers.get(model_name)
    if tokenizer is None:
        model = _load_model(model_name)
        with _models_lock:
            tokenizer = _counting_tokenizers.get(model_name)
            if tokenizer is None:
                tokenizer = copy.deepcopy(model.tokenizer)
                _count_tokens(tokenizer, ["x"])  # applies the settings, once
                _counting_tokenizers[model_name] = tokenizer
    return tokenizer


def _count_tokens(tokenizer, words: list[str]) -> list[int]:
    encoded = tokenizer(words, add_special_tokens=False, truncation=False, verbose=False)
    return [len(ids) for ids in encoded["input_ids"]]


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
        return _count_tokens(_load_counting_tokenizer(self.model_name), words)

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self.model.encode(texts, normalize_embeddings=True).tolist()
