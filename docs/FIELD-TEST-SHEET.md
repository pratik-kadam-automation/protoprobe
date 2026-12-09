# ProtoProbe field test sheet (Windows + real PLC)

One ordered pass over the whole app. Nearly everything so far was tested against simulators and fake devices on Linux: this sheet is the first real test.
Write **P** (pass), **F** (fail) or **S** (skipped, with the reason) in the Result column and what you saw in Notes. Copy the failed lines into a message: that is all the next fix needs.
Never write a customer, site or machine name, or a real IP, in a copy of this sheet that goes into the repository (the repository is public).

Test date: ______  App version (status bar, bottom right): ______  Windows version: ______  PC is on: [ ] office Wi-Fi [ ] plant LAN [ ] phone hotspot  VPN: [ ] on [ ] off
PLC under test: [ ] Siemens ______ [ ] Mitsubishi ______ [ ] Modbus device ______ [ ] none (do only parts 0 to 2, 9 and 10)

## 0. Install and start (on a clean PC if you can)
| # | Do this | Expect | Result | Notes |
|---|---|---|---|---|
| 0.1 | Download the installer from the dashboard's Commissioning card; check the hash with `Get-FileHash` against SHA256SUMS.txt | The numbers are equal | | |
| 0.2 | Run the installer; on the components page keep only the default ones | Installs without a UAC prompt; the install size is small | | |
| 0.3 | Start ProtoProbe | The window fits the screen at once, nothing is cut off; the tour opens once | | |
| 0.4 | Maximise, then restore the window | The content scales to fill, then scales back; no manual resizing needed | | |
| 0.5 | Scroll with the mouse wheel on Guided checklist, Commissioning and Output | Each page scrolls with the pointer over it | | |
| 0.6 | Settings > Colour scheme: try Industrial dark, light, High contrast | Text is readable in each | | |
| 0.7 | Help > Check for updates | Shows the installed and newest version; says what it will download | | |

## 1. Find my PLC (the scanner part) - plugged into the plant network
| # | Do this | Expect | Result | Notes |
|---|---|---|---|---|
| 1.1 | Connections > Find my PLC | Your network's first three numbers are filled in | | |
| 1.2 | Press Scan | Progress bar moves; no black windows flash up; the app stays usable | | |
| 1.3 | Compare with a real scanner you trust (Advanced IP Scanner) on the same network | Every device it lists also appears here (list the ones missing) | | |
| 1.4 | Press Stop during a scan | It stops within a few seconds | | |
| 1.5 | Click a PLC row | The detail pane says what it looks like and which ports answered | | |
| 1.6 | Get vendor names, then Scan again | Manufacturer names appear (needs internet) | | |
| 1.7 | Add as connection | A connection appears on Connections with the right protocol | | |
| 1.8 | Click the column headings | The table sorts; IP sorts by number | | |

## 2. Read one value (prove the connection)
| # | Do this | Expect | Result | Notes |
|---|---|---|---|---|
| 2.1 | Connections > Read a Value, type one address you know (for example MW10, D100, 40005) | The value matches the PLC's own software / HMI | | |
| 2.2 | Change the value on the machine and read again | The new value shows | | |
| 2.3 | Type a wrong address | A refusal in plain words, not a blank or a crash | | |
| 2.4 | Unplug the PLC cable and read | A plain-words reason (timeout / unreachable) and a hint about the network | | |
| 2.5 | Siemens only: PUT/GET off in the PLC, then read | The message mentions PUT/GET and optimised blocks | | |
| 2.6 | Mitsubishi only: Connection doctor | A verdict that names UDP / TCP and the port that answers | | |

## 3. Scan for live tags
| # | Do this | Expect | Result | Notes |
|---|---|---|---|---|
| 3.1 | Scan for live tags with a preset for your PLC | Rows appear; Scan results fills | | |
| 3.2 | Run the machine while the scan runs | Rows that change are marked Changed = Yes | | |
| 3.3 | Type words in the Filter box (for example `yes`) | Only matching rows stay; the count line says "Showing X of Y" | | |
| 3.4 | Click a row; click a heading | The detail pane fills; the table sorts | | |
| 3.5 | Tick two rows, Add selected to tag list | Tags appear on Live values with the right values | | |
| 3.6 | Search for a known value | The matching rows are shown | | |
| 3.7 | Export suggestions | A CSV or JSON file is written and opens | | |

## 4. Capture traffic (the Wireshark part) - run ProtoProbe as administrator
| # | Do this | Expect | Result | Notes |
|---|---|---|---|---|
| 4.1 | Connections > Capture traffic, pick the right adapter | Adapter names are told apart (Wi-Fi / Ethernet / VPN) | | |
| 4.2 | Start, then Read a Value on the same connection | Packets to and from the PLC appear with the protocol named | | |
| 4.3 | Are the PC's own outgoing packets shown, not only the PLC's replies? | Both directions (write what you saw) | | |
| 4.4 | Click a line | The bytes show | | |
| 4.5 | Make a read fail (wrong port) and look at the verdict | It says why in plain words | | |
| 4.6 | Save .pcap and open it in Wireshark | Wireshark opens it and shows the same packets | | |
| 4.7 | Open a .pcap made in Wireshark | The lines, filter and verdict work | | |
| 4.8 | Without administrator rights | It says so and points to the Connection doctor | | |
| 4.9 | If Wireshark is installed: Analyse with Wireshark | The Expert Information text appears | | |
| 4.10 | Capture in Wireshark button (Wireshark + Npcap installed) | Wireshark opens already capturing on the chosen adapter; does it need administrator? (write it down) | | |
| 4.11 | Capture with: Wireshark's engine, Start, do a read, Stop | Wireshark-decoded lines appear in ProtoProbe's window; after Stop our verdict shows | | |
| 4.12 | Connections > Connection states, with a read running over TCP | The PLC shows ESTABLISHED with the program name; a wrong port shows SYN_SENT and the verdict says the PLC never answered | | |
| 4.13 | Live values with a poll interval of 0.5 s and 50 tags | The table updates smoothly, selection stays, no flicker (this is the refresh-speed change) | | |

## 5. Modbus test screen (any Modbus device, or none)
| # | Do this | Expect | Result | Notes |
|---|---|---|---|---|
| 5.1 | Read holding registers of a known device | Values match; request and response bytes shown | | |
| 5.2 | Find unit IDs 1-247 | The device's unit is listed | | |
| 5.3 | Modbus RTU over a USB-RS485 adapter | Same, or a clear reason (baud, parity, A/B swapped) | | |
| 5.4 | Look for any write function | There is none | | |

## 6. Guided checklist and files
| # | Do this | Expect | Result | Notes |
|---|---|---|---|---|
| 6.1 | Open the checklist | 7 steps; each shows one line; How? opens details | | |
| 6.2 | Step 4: Add photos / clips / audio | Files are copied into the visit folder; your originals are untouched | | |
| 6.3 | Tick, skip (with a reason), close and reopen the app | The state is kept | | |
| 6.4 | Copy the site report | It lists the steps and the files | | |

## 7. Commissioning, Node-RED flow, Test lab
| # | Do this | Expect | Result | Notes |
|---|---|---|---|---|
| 7.1 | Commissioning wizard, then export the pack; import it on the dashboard | The dashboard accepts it | | |
| 7.2 | Workflow: Copy JSON to test, Copy template for the M300 report | The shapes match the gateway's report format | | |
| 7.3 | Node-RED flow screen (VPN on, dashboard address and flow code typed) | A flow comes back; Copy and Save work | | |
| 7.4 | Paste that flow into a TEST gateway only (never production) | It imports; values reach the broker | | |
| 7.5 | Test lab: start the built-in broker, the simulated PLC and Node-RED (Set up for me first) | Each shows running; Node-RED page opens | | |
| 7.6 | Test lab: Grafana (Set up for me) | Starts, or the log says why (send `lab\logs\grafana.log`) | | |

## 8. Phone page (Guided checklist, step 4: Use my phone; needs the `phone-ui` branch, version 0.6.10)
| # | Do this | Expect | Result | Notes |
|---|---|---|---|---|
| 8.1 | Press Use my phone (QR code); allow Private networks if Windows asks; scan the QR code with a phone on the same Wi-Fi or hotspot | The page opens on the phone | | |
| 8.2 | Send a photo, a clip and a voice note | They arrive in the visit folder with the laptop's time | | |
| 8.3 | Office Wi-Fi that blocks device-to-device traffic | Say whether the phone could reach the laptop; if not, use the phone's hotspot | | |

## 9. Send diagnostics and updates
| # | Do this | Expect | Result | Notes |
|---|---|---|---|---|
| 9.1 | Help > Send diagnostics (VPN on) | The exact text is shown, Send stays disabled until you tick the box; the dashboard's Support reports page shows it | | |
| 9.2 | Install an older version, then Help > Check for updates > Update now | The installer replaces it in place and the app reopens; no UAC prompt | | |

## 10. Rules that must hold
| # | Check | Expect | Result | Notes |
|---|---|---|---|---|
| 10.1 | Look through every screen for anything that writes to a PLC | Nothing does | | |
| 10.2 | Look at the files in the app's folder and a Send diagnostics text | No password, token or real IP in what leaves the PC | | |
| 10.3 | Any black console window appearing at any point | None | | |

## 11. Site interview list and the phone going out of reach (0.6.14)
| # | Do | Expect | Pass | Fail |
|---|---|---|---|---|
| 11.1 | Guided checklist step 4: Use my phone, scan the QR code | The phone page shows 'Still to collect' with the 15 lines and 'Connected to the laptop' | | |
| 11.2 | On the phone record a short video for 'Video: the machine running' | The laptop table line turns to 'have (1)' within a few seconds; the file is under clips/ named video_running_... | | |
| 11.3 | Walk away until the phone leaves the Wi-Fi, record a photo and press Stop on the event buttons | The phone says 'Laptop out of reach, 2 waiting'; nothing is lost | | |
| 11.4 | Come back in range with the page still open | The waiting items go by themselves; the laptop lines tick; the event keeps the time it was pressed, not the arrival time | | |
| 11.5 | Open logs/phone-clock.csv | One line per item, 'late_seconds' matches how long you were away, the time looks right against the laptop clock | | |
| 11.6 | Turn the phone's Wi-Fi off in the middle of a bigger upload, then back on | It is sent again; the laptop has ONE copy of the file | | |
| 11.7 | Close the phone page while something waits, open the same address again | What waited is still listed and is sent (write down whether your phone's browser kept it) | | |
| 11.8 | Skip a line with no reason, then with a reason | The first is refused; the second shows 'skipped' and appears in the site report | | |

## 12. Sending the visit to the dashboard's drop box (0.6.15; needs the server side built and a pass)
| # | Do this | Expect | Pass / Fail | Note |
|---|---|---|---|---|
| 12.1 | Guided checklist > Set visit pass: type a wrong address (http://...), then a text that is not a pass | A sentence says why each is refused; nothing is saved | | |
| 12.2 | Paste the real address and pass | 'not sending (press Start sending)'; the pass is not visible anywhere (shown as dots) | | |
| 12.3 | Press Start sending | A question names the address and what is sent; No keeps it off; Yes starts | | |
| 12.4 | Add a photo and a short clip to the visit folder; press an event button | They appear on the dashboard (Visits page) within a minute, once each | | |
| 12.5 | Switch Wi-Fi off in the middle of a large clip, wait, switch it on | The label says it is waiting; the clip finishes without starting over; the dashboard has one copy | | |
| 12.6 | Close ProtoProbe in the middle of a clip, open it again | Sending carries on from where it stopped (press Start sending again if it asks) | | |
| 12.7 | Ask the dashboard person to close the visit, then to extend it | STOPPED with a sentence while closed; after the extension, press Start sending and it carries on | | |
| 12.8 | Press Forget pass | The pass is gone from this PC; the visit folder is untouched | | |
| 12.9 | Press Phone over the internet (QR), scan the QR with a phone on MOBILE DATA (Wi-Fi off) | The phone page opens over https, its address bar shows no `#t=` part, it says Connected | | |
| 12.10 | On the phone take a photo, then a 30-second video; look at the dashboard Visits page | Both are listed under the phone (PH-1) with the right label; the video size matches | | |
| 12.11 | Put the phone in flight mode, press Stop and Alarm, take a photo, then reload the page, then switch flight mode off | The page still opens; the items wait ("Waiting on this phone"); they arrive once after the signal returns | | |
| 12.12 | Ask the dashboard person to switch PH-1 off | The phone shows one sentence and keeps what it recorded; scanning a newly made link works again | | |
| 12.13 | Do 12.10 with an iPhone (Safari) and with an Android (Chrome) | Camera / video / voice pickers work; note which one pauses the page when the screen locks | | |
| 12.14 | Press What is still missing? before anyone shared a review, then after the dashboard's admin pressed Share on a review | First: a sentence that nothing was shared. Then: a window with the missing lines and the questions, nothing else (no facts or summary) | | |
| 12.15 | Press Ask for a review (add a short note), then press it again at once; on the dashboard open Visits; later press What is still missing? | A sentence that a review was asked for, then that it was already asked for; the Visits page shows "Review asked for by the laptop" with the note; before an admin shares, What is still missing? says the request is waiting | | |
| 12.16 | Enrol this laptop with the key from Visits > Laptops, choose a visit folder, add a photo | The visit opens by itself (Visits page shows a visit named after the laptop), the photo arrives, nothing else was pressed | | |
| 12.17 | Add photo / file for this line on 'Nameplate and PLC label', then look at the Visits page | The line shows as collected on the Visits page (N of 15) and What is still missing? no longer lists it | | |
| 12.18 | Switch the laptop off on the dashboard, then try to send | A sentence that the laptop was switched off, nothing is lost in the visit folder | | |
| 12.19 | Settings > Colour scheme: Glass dark; Window and text: drag transparency to 80% | The whole window becomes see-through, text still readable; back to 100% is solid | | |
| 12.20 | Settings > Typeface: pick another font, close and reopen the app | The text changes at once; after the restart the same font is used | | |

## What this sheet does NOT cover (not built yet, so not testable)
Capture with a real packet driver (Npcap) or of ARP / IPv6, serial-line sniffing, PROFINET and EtherNet/IP discovery, OPC UA and BACnet discovery,
built-in browser window for Node-RED, sending files from the checklist to the dashboard.
