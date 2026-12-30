def _get_recognizer(self, model_name: str) -> Any:
    with self._lock:
        if self._recognizer is not None and self._loaded_name == model_name:
            return self._recognizer
        try:
            sherpa_onnx = importlib.import_module('sherpa_onnx')
        except ImportError as exc:
            raise DcsctlError(SHERPA_INSTALL_HINT) from exc
        files = self._resolve_model_files(model_name)
        if files is None:
            raise DcsctlError(f'Sherpa-ONNX model files not found for {model_name}.')
        tokens, encoder, decoder, joiner = files
        model_type = 'nemo_transducer' if 'parakeet' in model_name.lower() or 'parakeet' in encoder.lower() or 'parakeet' in tokens.lower() else ''
        extra: dict[str, Any] = {}
        bpe_vocab = Path(tokens).parent / 'bpe.vocab'
        if bpe_vocab.is_file():
            extra['modeling_unit'] = 'bpe'
            extra['bpe_vocab'] = str(bpe_vocab)
        recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            tokens=tokens, encoder=encoder, decoder=decoder, joiner=joiner,
            num_threads=self._num_threads, sample_rate=SAMPLE_RATE_HZ,
            feature_dim=80, decoding_method='modified_beam_search',
            provider='cpu', hotwords_score=self._hotwords_score, model_type=model_type, **extra
        )
        warmup = recognizer.create_stream()
        warmup.accept_waveform(SAMPLE_RATE_HZ, [0.0] * (SAMPLE_RATE_HZ // 2))
        recognizer.decode_stream(warmup)
        self._recognizer = recognizer
        self._loaded_name = model_name
        return recognizer
