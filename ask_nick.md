# Questions for Nick

## Proning

1. **Prone episode gap threshold.** Currently no threshold: any supine (`not_prone`) position record between two prone records starts a new episode. Should a supine gap need a minimum duration (e.g. > 1 h, since patients who can't tolerate supine are re-proned within ~1 h) before it counts as a new episode? Affects `episode_start` and therefore who gets credit.

2. **No position record before an eligible hour.** Currently no trigger fires unless a `not_prone` position record exists before the hour (conservative). Should a patient with no position record yet be treated as supine and trigger? This could add many early triggers, since positioning is documented sparsely.
