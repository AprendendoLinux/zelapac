"""Fachada usada pelos testes: enxerga o núcleo e o módulo do gerenciador como um só."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import zelapac  # noqa: E402


class Facade(object):
    def __init__(self, backend_name):
        backend = __import__(backend_name)
        zelapac.use_backend(backend)
        self.__dict__["_backend"] = backend

    def __getattr__(self, name):
        for module in (self._backend, zelapac):
            if hasattr(module, name):
                return getattr(module, name)
        raise AttributeError(name)

    def Monitor(self, *args, **kwargs):
        options = {k: kwargs.pop(k) for k in ("history_log", "verifier_factory", "history_path", "history_dir", "history_reader")
                   if k in kwargs}
        kwargs["backend"] = self._backend.Backend(**options)
        return zelapac.Monitor(*args, **kwargs)
