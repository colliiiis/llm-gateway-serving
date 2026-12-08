import random

from locust import HttpUser, between, task

PROMPTS = [
    "ClickHouse Code: 241 Memory limit exceeded for query on events_local",
    "Kubernetes pod clickhouse-shard-0 terminated with exit code 137 OOMKilled",
    "ClickHouse Keeper Code: 999 session expired quorum lost",
    "How does ReplacingMergeTree deduplicate rows during background merges?",
]


class GatewayLoadUser(HttpUser):
    wait_time = between(0.05, 0.2)

    @task(9)
    def query_completions(self) -> None:
        prompt = random.choice(PROMPTS)
        self.client.post(
            "/v1/chat/completions",
            json={"model": "auto", "messages": [{"role": "user", "content": prompt}]},
            headers={"X-API-Key": "locust-load-key"},
        )

    @task(1)
    def scrape_metrics(self) -> None:
        self.client.get("/metrics")
