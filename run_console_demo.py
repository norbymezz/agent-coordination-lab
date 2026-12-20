from coordinator.application import CoordinatorApplicationConfig
from coordinator.console import ConsoleApplication

config = CoordinatorApplicationConfig(
    content_agent_url="http://127.0.0.1:8765",
    powerpoint_agent_url="http://127.0.0.1:8766",
    verification_agent_url="http://127.0.0.1:8767",
)

result = ConsoleApplication(config).run()
print("\nFINAL RESULT:", result)
