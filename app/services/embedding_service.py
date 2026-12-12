from fastembed import TextEmbedding

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

# Load the model once and reuse it.
_model = TextEmbedding(model_name=MODEL_NAME)


def embed(text: str) -> list[float]:
    """Generate a 384-dimensional multilingual text embedding."""
    if not text or not text.strip():
        raise ValueError("Cannot generate an embedding for empty text.")

    vector = list(_model.embed([text]))[0]
    result = [float(value) for value in vector]

    if len(result) != 384:
        raise ValueError(f"Expected 384 dimensions, got {len(result)}")

    return result
