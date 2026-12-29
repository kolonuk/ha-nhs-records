# Test image: the HA release we deploy against, plus the HA pytest plugin.
FROM ghcr.io/home-assistant/home-assistant:2026.9.3
RUN pip install --no-cache-dir pytest-homeassistant-custom-component "pypdfium2>=5.0.0" && \
    python3 -c "import homeassistant.const as c;print('HA',c.__version__)"
ENTRYPOINT []
