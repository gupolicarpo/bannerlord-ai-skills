# -*- coding: utf-8 -*-
# Validates a module's XML files against the game's XSD (XmlSchemas/<id>.xsd) BEFORE opening the game.
# MBObjectManager.MergeElements does elementSchema[xpath] without TryGetValue: any element whose name is not in the XSD
# (e.g. <PartyTemplate> instead of <MBPartyTemplate>) = KeyNotFoundException in Campaign.OnInitialize.
# Usage: python check_xml_names.py [<module folder>]   (default: $BANNERLORD_DIR/Modules/$BL_MODULE)
# Game folder: env BANNERLORD_DIR (default: the Steam install path).
import io, os, re, sys, glob
G = os.environ.get("BANNERLORD_DIR", "C:/Program Files (x86)/Steam/steamapps/common/Mount & Blade II Bannerlord").replace("\\", "/")
if len(sys.argv) > 1:
    MOD = sys.argv[1]
elif os.environ.get("BL_MODULE"):
    MOD = G + "/Modules/" + os.environ["BL_MODULE"]
else:
    sys.exit("usage: check_xml_names.py <module folder>  (or set BL_MODULE)")
def read(p): return io.open(p, encoding='utf-8', errors='replace').read()
def xsd_names(xid):
    p = G + "/XmlSchemas/%s.xsd" % xid
    return set(re.findall(r'<xs:element\b[^>]*\bname="([^"]+)"', read(p))) if os.path.exists(p) else None
def xml_names(p):
    s = re.sub(r'<!--.*?-->', '', read(p), flags=re.S)
    return set(re.findall(r'<([A-Za-z_][\w.\-]*)[\s/>]', s))
sub = read(MOD + "/SubModule.xml")
entries = re.findall(r'<XmlName\s+id="([^"]+)"\s+path="([^"]+)"', sub)
bad = 0; checked = 0; xslt_only = 0
for xid, path in entries:
    allowed = xsd_names(xid)
    if allowed is None: continue            # no XSD = no schema merge = cannot raise KeyNotFound
    f = MOD + "/ModuleData/" + path + ".xml"
    if not os.path.exists(f): xslt_only += 1; continue   # entry without a local XML = the module only applies its XSLT to another module
    checked += 1
    extra = sorted(xml_names(f) - allowed)
    if extra: bad += 1; print("ERROR %-14s %-40s not in the XSD: %s" % (xid, path + ".xml", extra))
print("%d files checked against an XSD, %d with errors (%d entries without a local XML, XSLT only)" % (checked, bad, xslt_only))
sys.exit(1 if bad else 0)
