# Security

The verifier executes model-written code. It runs inside bubblewrap with no network, a read-only root, a tmpfs, rlimits and a timeout, after a static screen. Treat this as defense in depth, not a guarantee; run it on a throwaway host.

Keys live under `~/.proofroute/keys` (mode 600) and are never committed. No mainnet, no real money.

Report issues privately via GitHub security advisories on this repo.
