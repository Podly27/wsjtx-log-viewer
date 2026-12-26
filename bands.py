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

# ADIF band limits in MHz; these classify received dial frequencies, not TX permissions.
BAND_LIMITS = [
    ('2190m',.1357,.1378),('630m',.472,.479),('560m',.501,.504),
    ('160m',1.8,2),('80m',3.5,4),('60m',5.06,5.45),('40m',7,7.3),
    ('30m',10.1,10.15),('20m',14,14.35),('17m',18.068,18.168),
    ('15m',21,21.45),('12m',24.89,24.99),('10m',28,29.7),('6m',50,54),
    ('4m',70,71),('2m',144,148),('1.25m',219,225),('70cm',420,450),
    ('33cm',902,928),('23cm',1240,1300),('13cm',2300,2450),('9cm',3300,3500),
    ('6cm',5650,5925),('3cm',10000,10500),('1.25cm',24000,24250),
    ('6mm',47000,47200),('4mm',75500,81000),('2.5mm',119980,120020),
    ('2mm',142000,149000),('1mm',241000,250000),
]


def frequency_band(hz):
    return next((band for band,low,high in BAND_LIMITS if low*1000000 <= hz <= high*1000000), '')
