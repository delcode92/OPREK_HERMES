"""mini_hermes — compact Hermes clone.

Purpose: smallest useful Hermes. CLI chat + telegram gateway sharing one
agent loop, one prompt builder, one sqlite store.

Data flow: config/env -> runtime_provider -> Agent.run_conversation ->
provider API <-> tools -> store (sqlite+FTS5). Gateway only adds Telegram
inbound/outbound around the same Agent.
"""
