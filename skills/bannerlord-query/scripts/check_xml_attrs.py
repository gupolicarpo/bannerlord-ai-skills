# -*- coding: utf-8 -*-
# Checks ELEMENTS and ATTRIBUTES of the objects in a ModuleData XML against the game's XSD (XmlSchemas/<type>.xsd).
# The game's Deserialize reads attributes by fixed name (e.g. PartyTemplateStack min_value/max_value/troop): a wrong
# name = null = NullReferenceException in Campaign.OnInitialize. Run BEFORE opening the game.
# Usage: python -P check_xml_attrs.py <xml> <xsd> [id-regex]   (empty regex = every object with an id)
#   e.g.: python -P check_xml_attrs.py "<BANNERLORD_DIR>/Modules/<BL_MODULE>/ModuleData/my_partyTemplates.xml" partyTemplates.xsd my_template
# Game folder: env BANNERLORD_DIR (default: the Steam install path).
import os, re, sys
import xml.etree.ElementTree as ET
GAME = os.environ.get('BANNERLORD_DIR', r'C:\Program Files (x86)\Steam\steamapps\common\Mount & Blade II Bannerlord')
XSD_DIR = os.path.join(GAME, 'XmlSchemas')
NS = '{http://www.w3.org/2001/XMLSchema}'

def schema(xsd):
    root = ET.parse(xsd if os.path.isabs(xsd) else os.path.join(XSD_DIR, xsd)).getroot()
    per_element = {}
    for el in root.iter(NS + 'element'):
        name = el.get('name')
        if name:
            per_element.setdefault(name, set()).update(a.get('name') for a in el.iter(NS + 'attribute') if a.get('name'))
    everywhere = set(a.get('name') for a in root.iter(NS + 'attribute') if a.get('name'))
    return per_element, everywhere

def check(xml_path, xsd, id_regex=''):
    per_element, everywhere = schema(xsd)
    root = ET.parse(xml_path).getroot()
    problems = []
    for obj in root.iter():
        oid = obj.get('id')
        if not oid or (id_regex and not re.search(id_regex, oid)):
            continue
        for node in obj.iter():
            if node.tag not in per_element:
                problems.append((oid, 'ELEMENT <%s> does not exist in the XSD' % node.tag))
                continue
            for attr in node.attrib:
                # _replaceWhileMerging: the game injects it into every complex XSD type on load (MBObjectManager).
                if attr not in per_element[node.tag] and attr != '_replaceWhileMerging':
                    where = 'exists in the XSD but not in <%s>' % node.tag if attr in everywhere else 'does not exist in the XSD'
                    problems.append((oid, '<%s %s=...> %s' % (node.tag, attr, where)))
    return problems

if __name__ == '__main__':
    if len(sys.argv) < 3:
        print(__doc__ or 'usage: check_xml_attrs.py <xml> <xsd> [id-regex]'); sys.exit(2)
    found = check(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else '')
    print('%s vs %s: %s' % (os.path.basename(sys.argv[1]), os.path.basename(sys.argv[2]), 'OK' if not found else '%d problem(s)' % len(found)))
    for p in found:
        print('   ', p[0], '|', p[1])
    sys.exit(1 if found else 0)
