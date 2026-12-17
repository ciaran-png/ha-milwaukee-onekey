# Changelog

## Next release (after 0.1.0)

### Motion was wrong in 0.1.0

0.1.0 read motion from bytes 7 to 12 of the tag's status advert. Those bytes do not carry motion: on Thu 12/17/2026 they stayed the same while the tag lay still, while it was shaken and after. So in 0.1.0, Motion stayed on, Last Motion moved every few seconds, and Motion Events counted Home Assistant restarts. Please ignore what those entities showed.

What changed:
- Motion now comes only from the tag's own motion counter, which needs the owner key.
- Without the owner key, Motion, Last Motion and Motion Events are removed. Nothing else changes.
- With the owner key, they stay with the same entity ids. The count 0.1.0 stored is dropped, and the first check after the update records the tag's number without calling it a movement.
- New setting **Check for movement every**, default 30 minutes, 0 turns it off. Each check is one short connection to the tag.
- Last Motion is now the time a check noticed the counter went up. The tag moved some time before that.
- **Sync Tag Status** with the owner key now retries the counter read and shows an error if it could not read it. Before, it could say it worked while the counter stayed at an old number.
- Find it and Sync connect as soon as an adapter or proxy that can connect heard the tag in the last 2 minutes, instead of waiting for a changed advert.
- The tag sends a signal about every 3 seconds whether it moves or not. Text that said a resting tag checks in every 60 to 90 seconds was wrong and is corrected.
