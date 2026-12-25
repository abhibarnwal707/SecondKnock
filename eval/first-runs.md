# First-run scores on unseen conversations

Each set was written after the rules it tested, then scored **once** before anything was corrected. This is our best estimate of accuracy on conversations we have not seen.

| Set | Cases | Rules only | Rules + Groq `gpt-oss-120b` |
|---|---|---|---|
| A | 50 | 39 (78%) | not run |
| B | 50 | 39 (78%) | not run |
| B again, after fixing only A's failures | 50 | 42 (84%) | 45 (90%) |
| **C**, after fixing A's and B's failures | 40 | 32 (80%) | **35 (88%)** |

- **Expect about 88% on new conversations**, with the LLM on. The sets are small, so a few points either way is noise.
- The LLM was called 3 times for set B and 5 times for set C, at about ₹0.02 a call (list price) and 0.3 to 0.6 seconds.
- After the first run of A and B, six expected landmarks were relaxed (for example "Opposite City Hospital" instead of "City Hospital"), because the longer form is more useful to a courier. The first-run numbers above use the stricter answers.
- The most serious miss was in set C: "Quit messaging me" was not read as STOP. The rules now cover it, and the LLM has its own opt-out label for wording the rules miss.
- One person wrote all three sets, so they share that person's habits. A native speaker has not reviewed the Hindi and Tamil.
