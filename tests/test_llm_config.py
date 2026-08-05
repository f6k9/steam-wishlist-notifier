"""Provider resolution for the OpenAI-compatible LLM layer."""

from services.llama_agent import resolve_llm_config


class TestResolveLlmConfig:
    def test_groq_key_selects_groq_endpoint(self, clean_env):
        clean_env.setenv("GROQ_API_KEY", "gsk_x")
        key, url, model = resolve_llm_config()
        assert key == "gsk_x"
        assert url == "https://api.groq.com/openai/v1"
        assert "llama" in model

    def test_openai_key_selects_openai_endpoint(self, clean_env):
        clean_env.setenv("OPENAI_API_KEY", "sk-x")
        _, url, model = resolve_llm_config()
        assert url == "https://api.openai.com/v1"
        assert model.startswith("gpt")

    def test_groq_wins_when_both_keys_present(self, clean_env):
        # Existing deployments set GROQ_API_KEY; adding an OpenAI key elsewhere
        # must not silently redirect their traffic.
        clean_env.setenv("GROQ_API_KEY", "gsk_x")
        clean_env.setenv("OPENAI_API_KEY", "sk-x")
        _, url, _ = resolve_llm_config()
        assert url == "https://api.groq.com/openai/v1"

    def test_explicit_provider_overrides_inference(self, clean_env):
        clean_env.setenv("LLM_PROVIDER", "ollama")
        clean_env.setenv("LLM_API_KEY", "none")
        _, url, model = resolve_llm_config()
        assert url == "http://localhost:11434/v1"
        assert model == "llama3.3"

    def test_custom_base_url_and_model(self, clean_env):
        clean_env.setenv("LLM_API_KEY", "x")
        clean_env.setenv("LLM_BASE_URL", "http://localhost:1234/v1")
        clean_env.setenv("LLM_MODEL", "local-model")
        _, url, model = resolve_llm_config()
        assert url == "http://localhost:1234/v1"
        assert model == "local-model"

    def test_legacy_llama_variables_still_work(self, clean_env):
        clean_env.setenv("GROQ_API_KEY", "gsk_x")
        clean_env.setenv("LLAMA_MODEL", "llama-3.1-8b-instant")
        _, _, model = resolve_llm_config()
        assert model == "llama-3.1-8b-instant"

    def test_explicit_arguments_beat_environment(self, clean_env):
        clean_env.setenv("GROQ_API_KEY", "gsk_env")
        key, url, model = resolve_llm_config("arg-key", "http://arg/v1", "arg-model")
        assert (key, url, model) == ("arg-key", "http://arg/v1", "arg-model")

    def test_no_key_yields_none(self, clean_env):
        key, _, _ = resolve_llm_config()
        assert key is None
