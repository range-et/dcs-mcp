def is_available(self, model: str = 'sherpa-parakeet') -> bool:
    return importlib.util.find_spec('sherpa_onnx') is not None and self._resolve_model_files(model) is not None
