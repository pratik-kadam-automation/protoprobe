"""real_feed.py -- the real-PLC test: ProtoProbe reads the PLC (or a maker's simulator) and hands those values to the flow in the Test lab's Node-RED.
Pure functions. Modbus TCP holding registers in CONFIG are read by the flow itself; every other tag is fed through the lab broker on this laptop."""
import standard_config

PREFIX = "protoprobe-feed/"


def fed_tags(pack):
    """The tags the flow cannot read by itself."""
    return standard_config.modbus_points(pack)[1]


def messages(pack, values):
    """[(topic, payload text)] for the fed tags that have a number now. A tag with no value is not sent: nothing is made up."""
    mid, out = standard_config.machine_id(pack), []
    for tag in fed_tags(pack):
        v = values.get(tag["name"])
        if isinstance(v, bool):
            v = int(v)
        if isinstance(v, (int, float)) and v == v:
            scale = tag.get("scale", 1) or 1
            if scale != 1:                      # ProtoProbe's value is already scaled; the flow scales it again from CONFIG
                v = round(v / scale, 6)
            out.append((f"{PREFIX}{mid}.{tag['name']}", repr(v)))
    return out
