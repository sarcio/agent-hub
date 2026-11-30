"""Tests run against a throwaway data dir, never the real ~/.agent-hub."""
import os
import tempfile

os.environ["AGENT_HUB_HOME"] = tempfile.mkdtemp(prefix="agent-hub-test-")
os.environ["AGENT_HUB_SOCKET"] = "agenthub-test"
