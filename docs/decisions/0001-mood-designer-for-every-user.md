# 1. Open the mood designer to every user, with admin approval

Date: 2026-12-14. Status: accepted.

## Context

The mood designer (0.2.0) was admin only: its sidebar panel and every WebSocket command
required an admin. The owner wants the rest of the household to design moods too, without
letting them change what BB-8 and automations play.

Home Assistant can only show a sidebar panel to admins or to everyone (`require_admin`),
and only admins may subscribe to integration events such as
`sphero_bb8_ble_moods_updated`.

## Options

1. **Everyone gets everything.** Simple, but anyone could break an automation by saving or
   deleting a mood, or approve an agent's draft.
2. **Named users only**, picked by an admin. The sidebar entry would still show for
   everyone (Home Assistant's limit), so it adds a settings screen and a refusal page for
   little gain.
3. **Everyone designs and submits; admins approve** (chosen). Drafts already work this way
   for the agent.

## Decision

- The panel shows for every user. Listing, getting, previewing, playing once, device
  lists, submitting and withdrawing are open to every user; saving, approving and
  deleting stay admin only (`ADMIN_ONLY` in `websocket.py`).
- A submission is a draft carrying the submitter's user id and name. A draft is never
  replaced by anyone but its author (the same user, or the agent for its own drafts), and
  only an admin or its submitter can withdraw it. Other users see only a display name and
  whether a draft is theirs, not user ids.
- The panel follows changes through its own `sphero_bb8_ble/moods/subscribe` command,
  which any user may use. The event stays for automations.

## Consequences

- Any user can move a BB-8 with **Try on BB-8**. They could already do so with its
  entities and actions.
- The agent can no longer replace a user's draft of the same name: it is told to choose
  another name.
- The agent actions (`discard_draft`, `play_mood`, `preview_mood`) are open to any user, so
  they only use the agent's own drafts; otherwise they would bypass the panel's rules.
