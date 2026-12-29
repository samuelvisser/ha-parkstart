# ParkStart for Home Assistant

Unofficial Home Assistant integration for **ParkStart**, the parking permit portal that many Dutch
municipalities use for visitor parking (`parkstart-<municipality>.parkpermit.eu`).

Never forget to register a visitor's car again: park guests from Home Assistant, Apple Home (via
HomeKit Bridge) or Google Home, on a schedule, or automatically when their phone arrives.

> **Starting parking costs money**, just like starting it in the ParkStart app. The integration never
> repeats a start it is unsure about, and stops sessions that run longer than a limit you set.

## Features

- **Your saved plates become guests.** Every licence plate saved on your permit, named after the label
  you gave it in ParkStart, gets a switch: on while the car may park, turn it on to start parking, off
  to stop. Expose the switches to HomeKit and park guests from the Home app or Siri.
- **Two-way guest list.** Add or remove a guest in Home Assistant and it is added to or removed from
  ParkStart too; add one in the app and it shows up in Home Assistant.
- **Schedules.** Visits are events in a Home Assistant calendar. Parking starts when a visit starts and
  ends when it ends. A cleaner every other Monday, 10:00–15:00? One recurring event.
- **Skip one visit.** Every schedule gets a *next visit* switch. Turn it off and only that visit is
  skipped; the rhythm stays as it is.
- **Arrival.** Give a guest one or more arrival devices, such as their phones as your router sees
  them. Parking starts when the first comes home and stops once all have been away for a while.
  A device of someone who doesn't always come by car can be set to only stop parking.
- **ParkStart page in the sidebar** to manage guests, schedules and arrival devices.
- **Time limits.** Parking started by hand and parking started automatically each have a longest
  time (a week and a day by default); a session past its limit is stopped. Resident permits, such as
  your own car's permanent session, are never limited.
- **Blueprints** for push notifications, a repeating critical alert when a limit stopped parking,
  and long-parking reminders with quiet hours.
- **Sensors** for the permit balance, this month's parking cost and the number of parked cars.
- **Triggers** for automations: *parking started*, *parking ended*, *scheduled parking could not start*,
  and *parking stopped by its time limit*.
- Made for any municipality on ParkStart; in English and Dutch.

## Installation

### HACS

1. In HACS, open the menu › **Custom repositories**, add this repository as an **Integration**.
2. Install **ParkStart** and restart Home Assistant.
3. **Settings › Devices & services › Add integration › ParkStart.**
4. Enter your municipality (for example `Gouda`) or your portal's address, and the email address and
   password of your ParkStart account.
5. Say for each parking product whether it is a guest permit or a resident permit.

### Manual

Copy `custom_components/parkstart` into your Home Assistant `config/custom_components` folder and
restart Home Assistant.

## Use

### Guests

Open **ParkStart** in the sidebar. Guests who are parked (or about to be) are listed in a *Parked now*
section of their own, above the others. A guest whose switch was just turned on counts down the undo time, with an
*Undo* button that calls the start off. Each guest shows its plate, car and parking status, with buttons to
park until a time of your choice, stop, set an arrival device, or remove the guest. Add a guest with
their plate and a name.

The guest switches start parking until the end of the day by default. Change that to a fixed
duration in the integration's options.

Plates on a resident permit, such as your own car, are left out: they get no row, switch or device.

To put guests in Apple Home, pick a *HomeKit bridge for guests* in the options (off by default).
Each guest then gets an *Add to HomeKit* button (and *Remove from HomeKit* once added), which puts the guest's switch, and the next-visit
switch of their schedules, on that bridge. A bridge whose filter can't take one entity without
changing others is left alone, with a message.

Each guest has a device of its own under the account's, with the licence plate as its model and the integration's version as its
software version (HomeKit's *Firmware*), so the
plate shows in the device page and in HomeKit's accessory details. The device holds the guest's
switch, a *Parked until* sensor, a *License plate* sensor (under Diagnostic), the *Next visit* switch
of the guest's schedules, and device triggers (parking started, ended, failed, time limit) for that
guest only. The device's *Activity* lists the guest's parking sessions: when parking started and
until when (and whether automatically), when it stopped and what it cost, a time limit that
stopped it, and scheduled parking that could not start. Guests are called after the
account and the guest, such as *Parking Visitor A*. The *Guest name* template in the options
(pre-filled with `{{ account }} {{ name }}`, which does the same; emptied, it still does) sets the
whole name, such as `{{ name }} parking` (variables: `name` is the
guest's name, or the plate if it has none; `label` the name saved in ParkStart, empty if none;
`plate` the licence plate; `account` the name of the ParkStart entry). HomeKit, Google Home and voice assistants use that name too; the Home app may
keep the old name of a switch it already has until you remove it from HomeKit and add it again.
A new guest switch's entity id is made from the plate, not the guest's name, such as
`switch.parking_xx000x`: names change, plates don't, and a guest saved again under a new plate gets
a new switch rather than the old one's id.

A guest switch waits 15 seconds before it really starts (paid) parking, and shows as on meanwhile,
with `start_pending_until`. Turn it off within that time and nothing is started. Set this *undo
time* in the options (0 starts at once). Schedules, arrivals and actions never wait. A wait cut
short by a restart of Home Assistant starts nothing.

### Schedules

On the ParkStart page, create a schedule calendar (or pick existing calendars in the integration's
options). Add a schedule with a guest, a first date, times and how often it repeats.

Any event in a schedule calendar counts: its **title** is the guest's name as saved in ParkStart, or a
licence plate. A plate in the description works too, also for cars that are not saved.

If parking for a visit cannot start, you get a notification in Home Assistant and the trigger
*scheduled parking could not start* fires; the notifications blueprint can send it to your phone.

### Arrival

Pick arrival devices for a guest on the ParkStart page: device trackers (for example their phones
on your Wi-Fi), persons or binary sensors. Devices on your Wi-Fi right now are listed first, newest
first, with the network they're on, so a guest who just joined is easy to find; wired devices and
your network's own equipment are under *Everything else* (when the router tells Wi-Fi from wired,
as UniFi does). Some routers add their clients switched off in Home Assistant, which then can't tell
whether they are online: those from the last 30 days are listed on top as new, older ones in a group
of their own below the Wi-Fi devices. Picking one switches it on. *Refresh list* picks up devices that joined while the page was open. Each device shows its Wi-Fi (MAC) address when the router reports one, and you can search on it, with or without colons: handy for phones that have no name. On an iPhone it is under Settings › Wi-Fi › ⓘ › Wi-Fi Address. Parking starts when one of them changes from away
to home, and the parking it started stops once all of them have been away for the delay you set. Parking started any
other way is never stopped by a departure. Returning from *unavailable* (a restart) does not count as
an arrival.

Each picked device either *starts and stops parking* (the default) or *only stops parking*, for
someone who sometimes comes by bike or bus (`stop_only_entities` in `parkstart.set_guest`). Such a
device starts nothing when it arrives, but when it leaves while the car is parked, the parking stops
once all of the guest's devices have been away for the delay, however it was started: leaving while
parked means leaving by car.

On the page, each guest lists their devices, with 📶 on those that are home now. Once a departure is
going to stop the parking, a line below the devices counts down to the stop.

Phones use a private Wi-Fi address per network. Ask your guest to keep it fixed for your network
(iPhone: Settings › Wi-Fi › ⓘ › Private Wi-Fi Address › Fixed).

### Time limits

In the integration's options, **Longest manual parking** (default a week) and **Longest automatic
parking** (default 24 hours) set how long a session may last. Manual means started by hand: a
switch, the ParkStart page, an action, the app or the website. Automatic means a schedule or an
arriving phone. A session past its limit is stopped and `parkstart_limit_reached` fires.

When you sign in, you say for each **parking product** whether it is a **guest permit** or a
**resident permit**. Product names differ per municipality, so the integration pre-selects from
common names (such as *Bezoeker* or *Bewoner*) and lets you correct it. Only guest permits get
notifications, reminders and time limits; a resident permit that keeps your own car parked is left
alone. Change it later in the integration's options.

Each guest switch shows how its session was started (`started_by`: `manual` or `automatic`), whether
it is guest parking (`guest_parking`) and when its limit stops it (`limit_end`). Events carry the same
fields, so automations can treat manual and automatic parking differently.

### Blueprints: notifications, alerts and reminders

Messages are up to you, through automations. Three blueprints come with the integration:

| Blueprint | What it does |
| --- | --- |
| [Parking notifications](blueprints/automation/parkstart/parking_notifications.yaml) | Notify when guest parking starts, ends or a visit can't start, optionally only for manual or automatic parking. |
| [Time limit alert](blueprints/automation/parkstart/limit_alert.yaml) | A critical alert when a limit stopped parking, repeated until someone taps *Got it*, then cleared on every phone. A restart doesn't end it. |
| [Long parking reminder](blueprints/automation/parkstart/long_parking_reminder.yaml) | Remind you when a guest has been parked for a while (10 hours by default), then every few hours (5), with optional quiet hours. |

Import one under **Settings › Automations & scenes › Blueprints › Import blueprint** with its link
on GitHub, then create an automation from it. Each blueprint has a language choice (English or
Nederlands) for its messages.

### History

The bottom of the page lists past guest parking, newest first, with what each session cost and
a total per month. It comes from the portal's own history (the last year at first, then every few
hours and shortly after a session ends, for its final cost), read like any other update: never
during the sign-in pause. Sessions Home Assistant saw end show up at once, and are replaced by the
portal's version when it arrives.

### Actions

| Action | What it does |
| --- | --- |
| `parkstart.start_parking` | Start parking for guest switches or a licence plate, until an end time or for a duration. |
| `parkstart.stop_parking` | Stop parking. |
| `parkstart.add_guest` | Save a plate with a name in ParkStart. |
| `parkstart.remove_guest` | Remove a saved plate from ParkStart. |
| `parkstart.set_guest` | Set a guest's arrival devices, which of them only stop parking, and the leave delay. |
| `parkstart.acknowledge_limit_alert` | Stop a time-limit alert from coming back after a restart (the alert blueprint calls it on *Got it*). |
| `parkstart.get_history` | Return past sessions with their cost, newest first: for guests or a plate, in a period (`since`, `until`), at most `limit`. |

```yaml
action: parkstart.start_parking
target:
  entity_id: switch.parking_cleaner
data:
  duration: { hours: 3 }
```

```yaml
action: parkstart.get_history
data:
  since: "2026-01-01 00:00:00"
response_variable: history
# history.sessions: plate, name, start, end, minutes, cost, permit_type, started_by, ...
# history.total_cost: what they cost together
```

### Events

`parkstart_session_started`, `parkstart_session_ended`, `parkstart_start_failed`,
`parkstart_schedule_failed` and `parkstart_limit_reached`, also available as device triggers in the
automation editor. Session events carry `started_by` (`manual` or `automatic`), `source`, `guest`
(false for resident permits) and `limit_end`.

`parkstart_start_failed` fires whenever a start fails, however it was started (switch, page, action,
schedule or arrival), with the `reason`; Home Assistant also shows a notification for it. A scheduled
visit whose start failed also fires `parkstart_schedule_failed`, with `start_failed: true`, so
automations can tell it only once.

A `parkstart_limit_reached` alert is kept until `parkstart.acknowledge_limit_alert` is called for it
(for a day at most). After a restart it fires again as `parkstart_limit_alert_open`, with the same
data, so an alert that repeats until acknowledged carries on.

If the portal's web firewall blocks Home Assistant ("Web Page Blocked!"), the integration says so in
**Settings › Repairs**, its entities become unavailable and it checks only every 30 minutes, without
logging in, until the portal answers again. Only the portal's operator can lift such a block.

## How it works

ParkStart has no public API. The integration talks to the same endpoints the portal's own web pages
use, so a change to the portal can break it. It logs in once and never retries a refused login,
because the portal turns on a captcha after failed logins. If that happens, log in once on the
portal's website and re-authenticate in Home Assistant.

A ParkStart account can be logged in at one place at a time: logging in from Home Assistant signs
you out on the website or app, and logging in there signs Home Assistant out. So after a login
elsewhere, Home Assistant waits before it logs in again for its updates (*Pause after a login
elsewhere*, 15 minutes by default), and its entities are unavailable meanwhile, so it's clear that
Home Assistant can't park right now. Starting and stopping parking, from a switch, a schedule or an action, never waits: it logs in right away,
and before a start it reads the running sessions afresh, so a session started in the app is never
paid for twice. The portal sometimes answers a signed-out session with "403 Forbidden" instead of
its login page; Home Assistant treats that the same way.

The portal lists only active and planned sessions, so *cost this month* counts the sessions Home
Assistant saw; a session that starts and ends between two updates (every 5 minutes by default) is
missed.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

The tests run against a small fake portal (`tests/fake_portal.py`) and never contact a real one.

This project is not affiliated with ParkStart, parkpermit.eu or any municipality.
