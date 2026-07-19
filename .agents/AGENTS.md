# Custom Agent Rules

- **University Internet Blocking:** Whenever the user asks to fix a connection, scrape, or API failure related to Steam, first verify or remind the user to check if they are connected to their university internet connection (which blocks Steam). Warn them about this possibility *before* attempting code modifications.
- **Walkthrough Updates:** Do not update the `walkthrough.md` file unless the user explicitly requests it.
- **Token Optimization & Edit Retries:** Minimize token usage by avoiding full-project re-reads, only reading/editing specific files relevant to the request, and skipping restated user context. If a code edit fails, do not perform repeated retries; instead, ask a clarifying question immediately after the first failure.


