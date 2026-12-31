# Changelog

## 0.3.1, 2026-12-31

- When Home Assistant can't write to its storage folder, a tag can still be reloaded, disabled and removed without a restart. Home Assistant 2027.1 raises this error; earlier releases only log it.
- README: how to install from the built-in Marketplace on Home Assistant 2026.11 and newer.
- Setup no longer makes a deprecated call that does nothing on Home Assistant 2026.12. Nothing behaves differently.
- The tests also pass on the beta of Home Assistant 2027.1. Not run on a tag.

## 0.3.0, 2026-12-25

The changes to behaviour below were tested with a pretend tag on a Home Assistant test core. On one real tag, through a local adapter: the update, a timed movement check, and Find it, which was heard. The rest was not run on a real tag.

- **Motion** is now unknown until the tag's motion counter has been read, and unknown again when it was not read for 6 check intervals (3 hours by default). It used to read `off` in both cases, even when the owner key was wrong or no proxy could connect. A read from before a restart counts. An automation from `off` to `on`, like the README example, keeps working without a change: when a read finds movement while Motion is unknown, Motion first goes to `off` and then to `on`. After a gap in reads, Motion goes to `off` just before `on`, so an automation that waits only for `off` can fire at that moment.
- When the tag does not accept the owner key during a timed check, a message now appears under **Settings > System > Repairs**. It goes away when the key changes, the counter is read or the timed checks are turned off. An answer that the tag is busy (`0x1006`) does not count as a refused key. How a real tag answers a wrong key has not been seen. A tag that accepts the key but denies the counter read (error `0x1004`) is treated the same way, which was also only tested with a pretend tag.
- **Sync Tag Status** now names the owner key when the tag accepts the key but then denies the counter read. It used to say to try again in a minute.
- **Find it status** says Connecting while Home Assistant connects, and Ringing only once the ring command is sent. The state value `connecting` is unchanged and `ringing` is new. The end state `rang` is now shown as Ring accepted, and the card says "The tag accepted the ring.", because the tag's answer does not prove that it made a sound.
- When the tag answers Find it with an error, the message now says so. It used to say the tag could not be reached.
- **In Bluetooth Range** is now unknown after a start until the tag is heard or the away time has passed. It used to read `off`. A tag that was already away when Home Assistant stopped still starts as `off`, except at the first start after this update: earlier versions did not save it, so it goes unknown first and then `off`, and an automation that only waits for `off` can fire once then. A change is saved within about a minute, not only when Home Assistant stops. It also no longer stays `on` when the host restarted, the last signal is from before that restart, and the away time is set above 15 minutes; that case was tested with a pretend clock, not by restarting a host.
- The last heard time is now saved when Home Assistant stops. A tag that kept the same battery level and room could go back to an older time after a restart.
- Debug log: Find it, Sync and the movement checks now log the adapter or proxy that last heard the tag, the connect time, each command with the tag's answer and error code, and the outcome. A due movement check that is skipped logs its reason once. This integration's own log lines never contain the owner key.
- Wording only, nothing behaves differently: with the owner key, **Sync Tag Status** also sets the tag's clock (register `0x0037`) to the current time once it has read the motion counter. Sync has set the clock with the owner key since 0.1.0, but the README did not mention it and the 0.2.7 entry said Sync changes no setting. Both are corrected. The timed movement checks do not set the clock, and Sync without the owner key only reads.
- README: new **What is verified** section. It lists what was checked on the one tested tag (`48-21-2301`, firmware `2.2.2.0`), what was not, and the known limits. The first highlight no longer calls this the first such integration, which cannot be checked.

## 0.2.8, 2026-12-17

- README only, no code change: the sentence on where the owner key comes from now says only what the repo docs record. HACS shows the README of the latest release, so this release carries the corrected text.

## 0.2.7, 2026-12-17

- Ignoring a tag on the Discovered card no longer adds the card to **Settings > Dashboards > Resources**. Home Assistant up to 2026.11 loads the integration when a tag is ignored, and the card was registered at that point. It is now registered only when a tag is actually added, and removed when you remove the last tag you added. An ignored tag no longer keeps it there.
- If an earlier version left a `/milwaukee_onekey/frontend/milwaukee-tag-card.js` entry in **Settings > Dashboards > Resources** and you have no ONE-KEY tag added, delete that entry there. With a tag added, leave it: it is the card.
- **Sync Tag Status** is now a diagnostic button instead of a configuration one. It reads the tag; with the owner key it also sets the tag's clock.
- README: says what the repo knows about where the owner key comes from, and the owner key field points to it.

## 0.2.6, 2026-12-17

- The card is added to **Settings > Dashboards > Resources** only once a tag is set up. Before, it was added as soon as Home Assistant discovered a tag or the Add integration dialog opened, so a tag that was ignored, not a ONE-KEY tag, or never added left the resource behind.
- Settings now open only from **Configure**. The **Reconfigure** step showed the same form and saved the same options, so it is removed. Nothing saved changes.
- **In Bluetooth Range** no longer writes a state row about every 30 seconds while the tag is in range. Its `last_heard` attribute is now there only while the tag is away, where it changes together with the state. While the tag is in range, the card says when it was heard if **Last Seen** is enabled, and "recently" otherwise.
- README: Find it keeps trying to connect for up to a minute, not 45 seconds. The example automation uses the entity ids a new tag gets and a real notify action.

## 0.2.5, 2026-12-17

- The message when a tag does not accept the owner key said to check the key or clear it in Configure. The key is no longer shown and an empty field keeps it, so it now says to type the key again or turn on **Forget the saved owner key**.
- The invalid owner key message now says that an empty field changes nothing.

## 0.2.4, 2026-12-17

- The saved owner key is no longer sent to the browser. In 0.2.3 the Configure and Reconfigure forms sent it as the owner key field's starting value. It showed as dots, but the field's show button revealed it. Now the field always starts empty.
- Leaving the owner key field empty keeps the saved key. Typing a new key replaces it.
- New switch **Forget the saved owner key**, shown only while a key is saved, removes it. If a new key is typed at the same time, the switch wins and the key is removed.
- Tests cover keep, replace and forget in both forms, and check that the key is not in anything sent to the browser or in the log.

## 0.2.3, 2026-12-17

- The owner key field in Configure and Reconfigure is now a password field, so the key shows as dots instead of in clear on screen. A save that leaves the field alone still keeps the saved key.
- The HACS steps in the README now start with searching for the integration in HACS. Adding it as a custom repository is kept for before it is in the HACS default list.

## 0.2.2, 2026-12-17

Changed after review in the HACS store submission.

- Adding the card to a dashboard during setup now only ever appends it. If the dashboard already has this tag's card, nothing is added. Otherwise the card goes at the end of the dashboard's first view that can hold cards, and every card already there is left exactly as it was. Before, a card left behind by a removed tag was pointed at the new one, which changed a card the setup screen had not mentioned. The setup screen now says what happens.
- The card's style had one closing brace too many, so browsers skipped the rule that hides the chip in the card's header when the card is very narrow. Fixed.

## 0.2.1, 2026-12-17

- The room lookup no longer uses a Home Assistant call that is being retired, so it stops putting a warning in the log.
- Find it and Sync keep trying for up to a minute, so they can fall back to another receiver when the nearest one hears the tag but cannot connect.

## 0.2.0, 2026-12-17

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

### Setup and a card

- **Setup is one click and no typing.** The tag shows up on its own, or Home Assistant searches for it and tells you what to do if it hears nothing.
- **A dashboard card comes with the integration.** It shows which room the tag is in, when it was heard, the battery, and a Find it button. Setup can put it on a dashboard for you.
- **Rooms.** Nearest Scanner now has a `room` attribute: the area of the adapter or proxy that heard the tag. Give each proxy a room in Home Assistant and the card shows it.
- **Find it status** is a new sensor: waiting, connecting, rang or failed, with a plain reason when it fails.
- Existing tags keep working with the same entity ids.

### What was checked

On one real tag: motion count, sync, Find it and the room. Find it took about 34 seconds with a weak signal. The setup screens were tested with a pretend tag in a private Home Assistant.
