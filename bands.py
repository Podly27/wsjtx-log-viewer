"""Stable band colours, shared by station markers and the map legend."""
BAND_COLORS = {
    '2190m':'#4b5563', '630m':'#7c3aed', '560m':'#a855f7',
    '160m':'#92400e', '80m':'#7e22ce', '60m':'#c026d3',
    '40m':'#2563eb', '30m':'#0891b2', '20m':'#ea580c',
    '17m':'#ca8a04', '15m':'#15803d', '12m':'#65a30d',
    '10m':'#dc2626', '6m':'#db2777', '4m':'#0d9488',
    '2m':'#4f46e5', '1.25m':'#a16207', '70cm':'#9333ea',
    '33cm':'#0369a1', '23cm':'#be123c', '13cm':'#047857',
    '9cm':'#9f1239', '6cm':'#4338ca', '3cm':'#0e7490',
    '1.25cm':'#c2410c', '6mm':'#166534', '4mm':'#6b21a8',
    '2.5mm':'#9d174d', '2mm':'#854d0e', '1mm':'#1e40af',
    'submm':'#334155',
}


def normalized_band(text):
    band = text.strip().lower()
    return '2190m' if band == '2200m' else band


def band_color(band):
    return BAND_COLORS.get(normalized_band(band), '#64748b')


def band_sort_key(band):
    band = normalized_band(band)
    order = list(BAND_COLORS)
    return (order.index(band) if band in BAND_COLORS else len(order), band)


def band_label(band):
    return normalized_band(band) or 'Unknown'
