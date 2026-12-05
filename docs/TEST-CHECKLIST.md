# Test checklist (on a laptop with a real PLC, no dummy data)

Items 1 to 12 are the owner's findings of 2026-12-04. "Built" means code and tests exist; nothing here has been looked at on Windows or with a real PLC until you tick it.

| # | What to try | Status in 0.5.8 |
|---|---|---|
| 1 | Import a tag list as PDF, image and TXT (CSV was tested) | not changed; image / scanned PDF are refused with a message (no OCR) |
| 2 | Select rows in Scan results, then Add selected: no "zero is selected" | fixed in 0.5.3 |
| 3 | Scan results: type `I0.1`, `M0.2`, `DB1.DBW60` or `DW60` in **Find / add an address**: the table narrows; **Add this address** adds it even if no scan found it | built 0.5.8 (Siemens addresses only) |
| 4 | A connection is auto-selected; the second of three stays selected | fixed in 0.5.3 |
| 5 | Switch the colour scheme: no freeze | NOT measured, not changed |
| 6 | Humanise the wording | not done as a whole: list what still looks rough, with a screenshot |
| 7 | Wrong PLC family hint | built 0.5.3 (Siemens, Mitsubishi, Modbus only) |
| 8 | Guided step-by-step flow | built 0.5.9 as the **Guided checklist** tab (steps, not yet a forced order through the tag screens) |
| 9 | Tag search inline, no pop-up | built 0.5.8 (same box as 3) |
| 10 | Live values: type the number you see on the HMI, **Find tags with this value**, change it on the machine, Find again: the tags that keep matching show "seen 2x" | built 0.5.8 (also tries x10, /10, x100, /100) |
| 11 | Node-RED inside ProtoProbe | the **Node-RED flow** tab builds the import file (0.6.0); running Node-RED inside the app is not built |
| 12 | This list | this file |

## Capture and Find my PLC (0.5.8)
- Connections > **Capture traffic**: pick the adapter (Wi-Fi, Ethernet ...) from the list, choose "only the PLC" or "everything this adapter delivers", Start, do a read, Stop. Run ProtoProbe as administrator.
- Click a packet line to see its bytes. The filter box narrows lines by words (`S7`, an IP, `port 502`, `reset`, `error`).
- The text under the list says: why a read failed, retransmissions / resets / zero windows, connection set-up time, and the PLC's average and worst reply time. In "everything" mode it lists who talked to whom.
- Check on a real laptop: does the Wi-Fi adapter show packets? Are your own outgoing packets listed? Does a PLC read show "The PLC took N ms"?
- Connections > **Find my PLC**: columns Name, IP, Manufacturer, MAC. Press **Get vendor names** once (needs internet) so every maker is named; three Siemens / Intel prefixes are built in.
- **Open a capture file...**: save a short capture from Wireshark (default pcapng), open it here: the same verdict appears. Not yet tried with a real Wireshark file.
- **Analyse with Wireshark (tshark)**: needs Wireshark installed. After a capture press it: you should see Expert Information and conversations. Try Decode As with a PLC port (for example `tcp.port==5006,mbtcp`: use the protocol name Wireshark's own Protocol column shows). Not yet tried with real tshark output.

## Guided checklist (0.5.9)
- Sidebar > Commission > **Guided checklist**. Safety and the no-dummy-values rule are at the top. Press **Go to the next step**: the first pending step opens.
- Try Skip with an empty notes box: it must refuse. Write a reason, Skip again: the status turns "skipped". Close and reopen ProtoProbe: the statuses and notes are still there (`guided.json` next to workspace.json).
- Step 2 and 3 show "The app noticed ..." after you add a connection, read a value and fill the Commissioning answers. The step is never ticked for you.
- Step 4: the big clock is this laptop's time with seconds: check it against the Windows clock. Step 8: press **Stop**, **Alarm** ...: a line with the laptop time appears and stays after a restart.
- Step 10: type customer and machine, **Create folders**: look in the folder shown (photos, clips, audio, logs).
- Steps 11 and 13: tick or explain every line. **Copy site report** / **Save site report...** and read it.
- Not tried on Windows. Not built: the dashboard's copy of the checklist (the shared definition is `tests/fixtures/guided-checklist.json`), sample GIFs, photo / clip import, file-size warnings, compression, matching evidence to tags, diagnose mode with an AI, the final check's automatic data-flow test.

## Node-RED flow (0.6.0)
- First (owner): backend tag with `/api/flow-draft` and `FLOW_DRAFT_CODE` in the VM's `.env` (backend runbook 26). Without it the screen says "not switched on".
- Laptop on the VPN. Add a Modbus TCP connection to a real device, add tags, check the values against the machine's screen (no dummy values). Fill client, deployment, gateway and machine IDs on Commissioning.
- Sidebar > **Node-RED flow**: the connection is picked for you; every tag shows "yes" or "NO: reason". Set counters and on/off tags. Type the dashboard address and the flow code, **Build flow**.
- Wrong code must say so; no VPN must say so. A good answer shows tags, blocks, topic, node types and notes. **Copy flow**, paste into a TEST gateway's Node-RED (Import > Clipboard), set the broker and a unique client ID, keep the MQTT gate off first and compare one value.
- The summary says whether every node type is on the M300's installed list (`docs/m300-nodes.md`, from your screenshots). If a flow is REJECTED, Copy and Save are disabled: tell me which type was named.
- Not built: simulation on a local Node-RED, Node-RED inside the app, other protocols, safe deploy / rollback.


## Test lab (0.6.0)
- [ ] Test lab tab shows the yellow SIMULATION banner; programs not installed say "not found" with how to install.
- [ ] Start simulated PLC, Add it as a connection, Read a Value on `Sim_Speed`: a number that changes.
- [ ] With Node-RED installed: Start, Open in browser, import the Copy lab flow text; it reads the simulated PLC.
- [ ] With Mosquitto installed: Start, then MQTT check "Send a test message and listen" hears it.
- [ ] Closing ProtoProbe stops what it started (check Task Manager).
- [ ] Dashboard address: type it once in Send diagnostics or Node-RED flow; it is prefilled next time and on the other screen.

## Test lab, no installs (0.6.1)
- [ ] With no Mosquitto: Start on the Mosquitto row (or just press "Send a test message and listen"): the log says the built-in broker runs and the test message is heard.
- [ ] Node-RED row: Set up for me asks first, downloads, then Start: no black console window, and its page opens by itself in an app window.
- [ ] Stop on Node-RED, then Task Manager: no node.exe left over.
- [ ] Grafana row: Set up for me (the first real try of that download: if it says it could not download, the pinned version may need changing), then Start.
- [ ] Connection doctor on the Siemens row: the message says Read a Value / Capture traffic / Find my PLC.

## Workflow screen (0.6.2)
- [ ] Sidebar > Commission > **Workflow**: six steps, each ticks only after you really did it (read a value, values arriving, tags ticked for the JSON, run / count tags set, flow built). Step 6 is never ticked.
- [ ] **Copy JSON to test** pastes the JSON with live values; **Copy template for the M300 report** pastes only `deployment_id`, `gateway_id` and `data` with each name as its own value: paste it into the M300's report page and compare with a flow you know works.
- [ ] Node-RED flow tab: **Suggest from names** fills run / count guesses (check each); the tick box "Keep data while the internet is down" asks the dashboard for the queue + drain nodes. **Needs the backend branch `flow-store-forward` merged and tagged**: before that the dashboard ignores the option.
- [ ] Not tried on Windows or a real gateway.


## Installer components (0.6.5)
- [ ] Run `ProtoProbe-Setup-0.6.5.exe`: a page asks Standard / With the Test lab add-ons / Custom. Standard installs only ProtoProbe (small, nothing else downloaded).
- [ ] Choose the Test lab add-ons: after copying, the install shows "Downloading and setting up Node-RED..." (a few minutes), (Grafana is no longer fetched by the installer; use Test lab > Set up for me). No window pops up, no administrator prompt. Look at `%APPDATA%\ProtoProbe\lab\install-components.log` for what happened.
- [ ] If a download fails the install still finishes; Test lab > Set up for me adds the part later.
- [ ] Update from the app (Help > Check for updates) must NOT start any download (an old install has no add-ons chosen).
- [ ] **Never run on Windows before**: the Inno [Components] page and the hidden run step. The Grafana version (11.3.0) is still a guess.

## Auto-fit and zoom (0.6.6)
- [ ] Start ProtoProbe: it opens large enough to show every sidebar item and the Connections buttons without resizing.
- [ ] Maximise the window: text and buttons grow (up to about a third bigger); restore: they shrink back.
- [ ] Open several dialogs (Add Connection, Read a Value, Capture traffic) while maximised: tell me if one is cut off.
