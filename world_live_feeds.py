"""Small cached read-only feeds for the /live page: planes, ships, earthquakes, hazards, space station, world news,
weather, breaking headlines, public cameras, US storm warnings, Indian groundwater, river gauges, ocean buoys, polar ice and armed conflicts.

Isolated from trading code. No keys, no database, no background work: an upstream is called only when a
visitor asks and the cached copy has expired. If it fails, the last good copy is served with its real age.
"""
import asyncio, datetime, json, logging, math, os, re, statistics, time, zlib
from html.parser import HTMLParser
from urllib.parse import quote, urlencode, urlsplit
import httpx
from starlette.responses import JSONResponse

log = logging.getLogger(__name__)
MAX_BYTES = 8_000_000
HEADERS = {'User-Agent': 'CelesysLiveWorld/1.0 (https://celesys.ai/live/)', 'Digitraffic-User': 'celesys.ai/live', 'Accept': 'application/json'}
HUBS = {'london': ('London', 51.47, -0.45), 'newyork': ('New York', 40.64, -73.78), 'tokyo': ('Tokyo', 35.55, 139.78),
        'dubai': ('Dubai', 25.25, 55.36), 'losangeles': ('Los Angeles', 33.94, -118.41), 'frankfurt': ('Frankfurt', 50.03, 8.56),
        'sydney': ('Sydney', -33.95, 151.18), 'chicago': ('Chicago', 41.98, -87.90)}
AIRLINE = re.compile(r'^(?!EJA|EJM|LXJ|VJT|JTL|XOJ|TWY)[A-Z]{3}\d[A-Z0-9]{0,4}$')  # minus business-jet operators
HAZARDS = {'TC': 'cyclone', 'FL': 'flood', 'VO': 'volcano', 'WF': 'wildfire'}


def num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def point(lon, lat):
    lon, lat = num(lon), num(lat)
    return None if lon is None or lat is None or abs(lon) > 180 or abs(lat) > 90 else [round(lon, 3), round(lat, 3)]


AI_WORDS = re.compile(r"\b(AI|A\.I\.|AGI|LLMs?|GPT\S*|ChatGPT|OpenAI|Anthropic|Claude|Gemini|Grok|DeepSeek|Qwen\S*|Llama\S*|Mistral|Hugging Face|superintelligence|robots?|humanoids?|neural networks?|machine learning)\b")
SOCIAL = {'x.com', 'twitter.com', 'reddit.com', 'imgur.com', 'facebook.com', 'instagram.com', 'youtube.com', 'youtu.be', 'archive.ph'}
MODEL = re.compile(r'^[\w.-]{1,60}/[\w.-]{1,90}$')
ADULT = re.compile(r'nsfw|not-for-all|uncensor|abliterat|porn|erotic|hentai|undress|nud(e|ify)', re.I)


GAL = 'https://storage.googleapis.com/data.gdeltproject.org/gdeltv3/gal/%s00.gal.json.gz'  # GDELT's article list, one small file a minute
PLAIN = re.compile(r'logo|favicon|placeholder|default|share[-_]?image|og[-_]?image|avatar|\.svg', re.I)  # pictures of the outlet, not of the story
NEWSY = re.compile(r"\b(airspace|flights?|airports?|airlines?|killed|kills|dead|dies|deaths?|toll|explosions?|blasts?|earthquake|quake|evacuat\w+|crash\w*|attack\w*|strikes?|missiles?|drones?|cyclone|typhoon|"
                   r"hurricane|flood\w*|landslide|avalanche|stampede|derail\w*|collaps\w+|wildfire|eruption|tsunami|blackout|outage|hormuz|tankers?|oil prices?|outbreak|state of emergency|travel advisor\w+|ceasefire)\b", re.I)
# Singapore road cameras worth a look
SG_CAMS = {'2701': 'Causeway to Malaysia, Singapore', '4703': 'Second Link at Tuas, Singapore', '4798': 'Sentosa Gateway, Singapore'}


def text(v, n=60):
    return ' '.join(str(v or '').split())[:n]


CITIES = [('Hyderabad', 78.47, 17.38), ('Delhi', 77.21, 28.61), ('Mumbai', 72.88, 19.08), ('Bengaluru', 77.59, 12.97), ('Chennai', 80.27, 13.08),
          ('Kolkata', 88.36, 22.57), ('Jaipur', 75.79, 26.91), ('Srinagar', 74.8, 34.08), ('Dubai', 55.3, 25.2), ('London', -0.13, 51.51), ('Paris', 2.35, 48.86),
          ('Berlin', 13.4, 52.52), ('Oslo', 10.75, 59.91), ('Reykjavik', -21.9, 64.15), ('Moscow', 37.62, 55.76), ('Istanbul', 28.98, 41.01), ('Cairo', 31.24, 30.04),
          ('Lagos', 3.38, 6.52), ('Nairobi', 36.82, -1.29), ('Johannesburg', 28.05, -26.2), ('Tokyo', 139.69, 35.69), ('Sapporo', 141.35, 43.06), ('Seoul', 126.98, 37.57),
          ('Beijing', 116.4, 39.9), ('Singapore', 103.82, 1.35), ('Jakarta', 106.85, -6.21), ('Sydney', 151.21, -33.87), ('Auckland', 174.76, -36.85),
          ('New York', -74.01, 40.71), ('Toronto', -79.38, 43.65), ('Chicago', -87.63, 41.88), ('Denver', -104.99, 39.74), ('Los Angeles', -118.24, 34.05),
          ('Anchorage', -149.9, 61.22), ('Mexico City', -99.13, 19.43), ('São Paulo', -46.63, -23.55), ('Buenos Aires', -58.38, -34.6)]
STATES = {k: (n, x, y) for k, n, x, y in (v.split('|') for v in (
    'AL|Alabama|-86.8|32.8;AK|Alaska|-152|64;AZ|Arizona|-111.7|34.3;AR|Arkansas|-92.4|34.8;CA|California|-119.5|37.2;CO|Colorado|-105.5|39;CT|Connecticut|-72.7|41.6;'
    'DE|Delaware|-75.5|39;FL|Florida|-81.7|28.1;GA|Georgia (US)|-83.4|32.7;HI|Hawaii|-157|20.3;ID|Idaho|-114.6|44.4;IL|Illinois|-89.2|40;IN|Indiana|-86.3|39.9;'
    'IA|Iowa|-93.5|42;KS|Kansas|-98.4|38.5;KY|Kentucky|-85.3|37.5;LA|Louisiana|-92|31;ME|Maine|-69.2|45.4;MD|Maryland|-76.8|39;MA|Massachusetts|-71.8|42.3;'
    'MI|Michigan|-84.7|44.3;MN|Minnesota|-94.3|46.3;MS|Mississippi|-89.7|32.7;MO|Missouri|-92.5|38.4;MT|Montana|-109.6|47;NE|Nebraska|-99.8|41.5;NV|Nevada|-116.6|39.3;'
    'NH|New Hampshire|-71.6|43.7;NJ|New Jersey|-74.7|40.2;NM|New Mexico|-106.1|34.4;NY|New York State|-75.5|42.9;NC|North Carolina|-79.4|35.5;ND|North Dakota|-100.5|47.5;'
    'OH|Ohio|-82.8|40.3;OK|Oklahoma|-97.5|35.6;OR|Oregon|-120.6|43.9;PA|Pennsylvania|-77.8|40.9;RI|Rhode Island|-71.5|41.7;SC|South Carolina|-80.9|33.9;SD|South Dakota|-100.2|44.4;'
    'TN|Tennessee|-86.3|35.9;TX|Texas|-99.3|31.5;UT|Utah|-111.7|39.3;VT|Vermont|-72.7|44.1;VA|Virginia|-78.8|37.5;WA|Washington State|-120.4|47.4;WV|West Virginia|-80.6|38.6;'
    'WI|Wisconsin|-89.8|44.6;WY|Wyoming|-107.6|43').split(';'))}
WARNINGS = {'Tornado Warning': 'tornado', 'Tornado Watch': 'tornado', 'Severe Thunderstorm Warning': 'thunder', 'Blizzard Warning': 'snow',
            'Winter Storm Warning': 'snow', 'Ice Storm Warning': 'snow', 'Snow Squall Warning': 'snow', 'Hurricane Warning': 'cyclone', 'Flash Flood Warning': 'flood'}
# Groundwater telemetry on India's National Water Data Portal. Coordinates in that file are wrong for many wells
# (Ameerpet and Tarnaka sit kilometres away), so Hyderabad areas are placed from this table and the file's are ignored.
NWDP = 'https://nwdp.nwic.gov.in/api/3/action/datastore_search?'
DEPTH = 'Groundwater Level Telemetry 6 Hourly (meter)'
TS, TS_OLD, CG = 'ce37832e-2783-423f-90e2-ab40eaa32ed1', 'a125aa1f-c813-4216-a313-4616740b2c27', '137d0a1c-8fe0-4bb1-97a8-983c28ec96db'
HYD = ['HYDERABAD', 'MEDCHAL', 'RANGA REDDY']
WATER = {'hyderabad': ('Hyderabad', 78.462, 17.412, [(TS, HYD), (CG, HYD)], (TS_OLD, HYD))}
for _n, _x, _y, _id in (v.split('|') for v in """Andhra Pradesh|80.0|15.9|1c162dd4-5376-412a-bcaa-135eecdece94
Arunachal Pradesh|94.7|28.2|6cb9710f-b898-401c-8f08-ed3955621c15
Assam|92.9|26.2|b9e460b1-84f9-42c3-b85c-ec51d696957b
Bihar|85.3|25.6|94975719-0754-4fc0-853d-435413e5b0ff
Chandigarh|76.78|30.73|0e479a80-ec78-4771-b7f7-7ffaca8dc26a
Chhattisgarh|81.9|21.3|40c11a45-e4ca-46a6-9af7-497844bf5267
Delhi|77.21|28.61|4fad50b3-1bce-43e0-a794-ffaf57d2a139
Goa|74.1|15.35|6a4a0630-f612-4d57-b340-51c151ab7562
Gujarat|71.6|22.7|b496e769-a678-4948-bd91-de3894fb9471
Haryana|76.1|29.1|bfc07a76-e85b-4e35-89d6-f707fb3a3128
Himachal Pradesh|77.2|31.8|619aec0d-d2f4-4229-a941-4a5fb78a614c
Jammu and Kashmir|75.3|33.8|64f88a38-4f7d-4ae0-b316-8ffc4fdb48da
Jharkhand|85.3|23.6|83339d36-e9b1-4734-8604-b5c5727e5e6e
Karnataka|76.1|14.7|b9a76d29-078e-4551-8092-e22f0e60bb45
Kerala|76.4|10.4|570f6e27-38e7-4cda-a855-ee63ed9c26bb
Madhya Pradesh|78.4|23.5|ad5b97a5-9c42-443b-8069-e1c33875239c
Maharashtra|75.9|19.4|53d52a41-1853-449a-b54c-566054a5ad58
Meghalaya|91.3|25.5|5839112c-afb1-472e-9326-6eaa23c9a12f
Nagaland|94.5|26.1|d66c54d5-db07-4d24-a751-16443f884228
Odisha|84.4|20.5|41c4bba1-a67d-421d-941f-b59e1c7691cd
Puducherry|79.81|11.94|c234c878-5111-459c-b425-b3baa4a0c08c
Punjab|75.4|30.9|8d6526d8-e33d-4401-bea1-e34d259d7070
Rajasthan|74.2|26.6|931ff862-f13e-4754-83f9-55e0dc894f2d
Tamil Nadu|78.4|11.1|3bd0c6d5-dd9b-4c07-9c60-6410c1c6bd56
Telangana|79.2|17.9|
Tripura|91.7|23.7|cd023229-a909-4b92-b5e0-5b2f5a34f850
Uttar Pradesh|80.9|27.1|4805b4dc-2d3d-4440-bfbd-968d749493e2
Uttarakhand|79.2|30.1|6a5836fd-03e8-449c-908f-b98e1f7ffa10
West Bengal|87.9|23.3|75641310-f255-4856-bbac-31306f464488""".splitlines()):
    WATER[_n.lower().replace(' ', '-')] = (_n, float(_x), float(_y), [(_id, None)] if _id else [(TS, None), (CG, None)], None)
# Cities with several open Sensor.Community outdoor dust sensors. Places with fewer than 4 working sensors are not shown.
DUST = [('London', -0.12, 51.51), ('Paris', 2.35, 48.86), ('Berlin', 13.4, 52.52), ('Hamburg', 10, 53.55), ('Munich', 11.57, 48.14), ('Amsterdam', 4.9, 52.37), ('Brussels', 4.35, 50.85),
        ('Warsaw', 21.01, 52.23), ('Krakow', 19.94, 50.06), ('Prague', 14.43, 50.08), ('Vienna', 16.37, 48.21), ('Budapest', 19.04, 47.5), ('Sofia', 23.32, 42.7), ('Plovdiv', 24.75, 42.14),
        ('Belgrade', 20.46, 44.79), ('Skopje', 21.43, 42), ('Sarajevo', 18.41, 43.86), ('Bucharest', 26.1, 44.43), ('Athens', 23.73, 37.98), ('Rome', 12.5, 41.9), ('Milan', 9.19, 45.46),
        ('Madrid', -3.7, 40.42), ('Zurich', 8.54, 47.38), ('Stockholm', 18.07, 59.33), ('Dublin', -6.26, 53.35), ('Kyiv', 30.52, 50.45), ('Moscow', 37.62, 55.76), ('Saint Petersburg', 30.34, 59.93),
        ('Yerevan', 44.51, 40.18), ('Kathmandu', 85.32, 27.71), ('Bangkok', 100.5, 13.75), ('Lahore', 74.34, 31.55), ('Karachi', 67.01, 24.86), ('Tokyo', 139.69, 35.69), ('Sydney', 151.21, -33.87), ('Buenos Aires', -58.38, -34.6)]
AREAS = {k.strip(): (n.strip(), float(x), float(y)) for k, n, x, y in (v.split('|') for v in """Ali Café|Amberpet, Ali Cafe|78.512|17.390
Aliyabad_1|Aliabad|78.472|17.345
Ameerpet_1|Ameerpet|78.448|17.437
Bahadurpura_1|Bahadurpura|78.457|17.353
Barkas_1|Barkas|78.487|17.304
Boiguda|Bhoiguda|78.494|17.425
Bowenpally_2|Bowenpally|78.480|17.470
Bowenpally_1|Bowenpally, second well|78.474|17.474
Chandraingutta|Chandrayangutta|78.478|17.319
Chilkalguda|Chilkalguda|78.507|17.426
Cme Premises, Chinthalbasti|Chintal Basti|78.452|17.408
Darul Shifa|Darulshifa|78.482|17.371
Fever Hospital, Nallakunta|Nallakunta|78.502|17.397
Golconda Mandal|Golconda|78.401|17.384
Govt.Jr.College,West Maredpally|West Marredpally|78.502|17.446
West Maredpally_1|West Marredpally, second well|78.498|17.450
Govt. Polytechnic, Masab Tank.|Masab Tank|78.455|17.402
Gudimalkapur_1|Gudimalkapur|78.435|17.385
Himayanagar|Himayatnagar|78.485|17.402
Indira Park|Indira Park|78.487|17.413
Juvinile Home|Saidabad|78.510|17.357
Kishanbag And Pooranapool 2|Kishanbagh|78.455|17.362
Kulsanapur|Kulsumpura|78.455|17.376
Langer House_1|Langar Houz|78.418|17.377
Langarhouse_1|Langar Houz, second well|78.412|17.373
Maredpally(S)|East Marredpally|78.510|17.447
Musheerabad Mandal|Musheerabad|78.500|17.418
Nimh,Hasmathpet|Hasmathpet|78.482|17.480
Shalivahana Nagar|Shalivahana Nagar|78.520|17.369
S.R.Nagar|SR Nagar|78.443|17.443
Tarnaka_1|Tarnaka|78.538|17.428
Tirumalgiri_1|Tirumalagiri|78.505|17.475
Uppuguda|Uppuguda|78.488|17.330
Vengal Rao Park, Srinagar Colony|Srinagar Colony|78.440|17.425
Attapur_3|Attapur|78.429|17.366
Autonagar_1|Autonagar|78.572|17.343
Bhupesh Guptha Nagar Jillalguda|Jillelaguda|78.523|17.325
Gachibowli_1|Gachibowli|78.350|17.440
Gaganpahad|Gaganpahad|78.425|17.287
Gopanpally|Gopanpally|78.305|17.450
Hafeezpet_1|Hafeezpet|78.358|17.484
Hayathnagar_1|Hayathnagar|78.605|17.327
Himayath Sagar|Himayat Sagar|78.355|17.320
Kattedan, Rajendranagar|Katedan|78.438|17.310
Kharmanghat|Karmanghat|78.535|17.341
Kondapur_2|Kondapur|78.363|17.463
Madhapur_1|Madhapur|78.391|17.448
Mailardevpally|Mailardevpally|78.443|17.325
Mansoorabad_1|Mansoorabad|78.562|17.353
Miyapur_1|Miyapur|78.357|17.497
Miyapur-PZ_1|Miyapur, second well|78.351|17.502
Nanakramguda_1|Nanakramguda|78.345|17.417
Raidurgam|Raidurg|78.385|17.425
Rajendranagar_2|Rajendranagar|78.402|17.320
Rajendranagar_1|Rajendranagar, second well|78.408|17.326
Sahednagar Colony|Saheb Nagar|78.572|17.326
Saroornagar_1|Saroornagar|78.533|17.356
Saroornagar-pz_1|Saroornagar, second well|78.528|17.351
Serilingampally_2|Serilingampally|78.317|17.484
Serilingampally_1|Serilingampally, second well|78.323|17.479
Shivarampally|Shivarampally|78.432|17.335
Vanasthalipuram-Pz|Vanasthalipuram|78.560|17.334
Alwal_2|Alwal|78.503|17.502
Bollaram/ Alwal|Bolarum|78.517|17.528
Chengicherla|Chengicherla|78.609|17.436
Hasmathpet_1|Hasmathpet, second well|78.488|17.485
Jeedimetla/Peta Basheerabad|Jeedimetla|78.480|17.513
Kapra_1|Kapra|78.568|17.487
Kphb|KPHB Colony|78.391|17.493
Kukatpalli|Kukatpally|78.411|17.485
Mahendrahills|Mahendra Hills|78.525|17.456
Malkajgiri|Malkajgiri|78.532|17.447
Moula-Ali|Moula Ali|78.560|17.465
Moulali_1|Moula Ali, second well|78.566|17.460
Moulali-Pz_1|Moula Ali, third well|78.554|17.460
Nacharam_2|Nacharam|78.557|17.430
Nacharam (Mallapur)|Mallapur|78.577|17.447
Nagole_1|Nagole|78.566|17.374
Neredmet|Neredmet|78.535|17.478
Pirjadiguda (Medipally)|Peerzadiguda|78.600|17.399
Quthbullapur_1|Quthbullapur|78.458|17.500
Ramanthapur_1|Ramanthapur|78.532|17.394
Shaktinagar Moosapet|Moosapet|78.424|17.468
Uppal Ghmc|Uppal|78.560|17.401
Uppal_1|Uppal, second well|78.566|17.406
Amberpet_1|Amberpet|78.517|17.386
Bagh Lingampally-PZ_1|Baghlingampally|78.497|17.402
Begampet (Balkampet)|Balkampet|78.450|17.446
Begampet (IMD)|Begumpet|78.468|17.452
Erragadda-PZ_1|Erragadda|78.432|17.456
Falaknama_1|Falaknuma|78.474|17.331
Lalaguda-Pz_1|Lalaguda|78.520|17.437
Osmania University (Inhouse)|Osmania University|78.527|17.413
Shanti nagar_1|Shanti Nagar|78.456|17.397""".splitlines())}


# River gauges that publish without a key: id|river|place|lon|lat|source|station
GAUGES = [v.split('|') for v in """mississippi|Mississippi|St. Louis|-90.18|38.63|us|07010000
mississippi|Mississippi|Baton Rouge|-91.19|30.45|us|07374000
missouri|Missouri|Omaha|-95.92|41.26|us|06610000
ohio|Ohio|Louisville|-85.8|38.28|us|03294500
colorado|Colorado River|Lees Ferry, Grand Canyon|-111.59|36.86|us|09380000
columbia|Columbia|The Dalles|-121.17|45.61|us|14105700
potomac|Potomac|Washington, DC|-77.13|38.95|us|01646500
hudson|Hudson|Green Island, New York|-73.69|42.75|us|01358000
riogrande|Rio Grande|Castolon, Texas|-103.52|29.13|us|08374550
sacramento|Sacramento|Freeport, California|-121.5|38.46|us|11447650
fraser|Fraser|Hope, British Columbia|-121.45|49.39|ca|08MF005
mackenzie|Mackenzie|Norman Wells|-126.85|65.27|ca|10KA001
stlawrence|St. Lawrence|Montreal|-73.62|45.42|ca|02OA016
ottawa|Ottawa River|Ottawa|-75.83|45.35|ca|02KF005
redriver|Red River|Winnipeg|-97.13|49.9|ca|05OJ015
saskatchewan|Saskatchewan|The Pas|-101.21|53.84|ca|05KJ001
thames|Thames|Kingston, London|-0.309|51.415|uk|3400TH
seine|Seine|Paris|2.366|48.845|fr|F700000103
loire|Loire|Blois|1.335|47.585|fr|K447001001
rhone|Rhône|Tarascon|4.652|43.787|fr|V720001002
rhine|Rhine|Cologne|6.963|50.937|de|KÖLN
elbe|Elbe|Dresden|13.739|51.054|de|DRESDEN
danube|Danube|Passau|13.459|48.576|de|PASSAU DONAU
vistula|Vistula|Warsaw|21.108|52.186|pl|152210040
vistula|Vistula|Kraków|19.843|50.04|pl|150190340""".split('\n')]
# Polar stations and snow towns, with weather from MET Norway
COLD = [('South Pole', 0, -89.9, 's'), ('Vostok, coldest place on record', 106.83, -78.46, 's'), ('McMurdo Station', 166.67, -77.85, 's'), ('Maitri, Indian station', 11.73, -70.77, 's'),
        ('Bharati, Indian station', 76.19, -69.41, 's'), ('Concordia Station', 123.33, -75.1, 's'), ('Palmer Station', -64.05, -64.77, 's'),
        ('North Pole', 0, 89.9, 'n'), ('Himadri, Indian station in Svalbard', 11.93, 78.92, 'n'), ('Longyearbyen, Svalbard', 15.64, 78.22, 'n'), ('Nuuk, Greenland', -51.72, 64.18, 'n'), ('Summit, Greenland', -38.46, 72.58, 'n'),
        ('Utqiagvik, Alaska', -156.79, 71.29, 'n'), ('Resolute, Canada', -94.83, 74.7, 'n'), ('Murmansk, Russia', 33.08, 68.97, 'n'), ('Oymyakon, Siberia', 142.79, 63.46, 'n'),
        ('Leh, Ladakh', 77.58, 34.16, 'm'), ('Gulmarg, Kashmir', 74.38, 34.05, 'm'), ('Manali, Himachal', 77.19, 32.24, 'm'), ('Auli, Uttarakhand', 79.57, 30.53, 'm'), ('Everest base camp', 86.85, 28.0, 'm'),
        ('Niseko, Japan', 140.69, 42.8, 'm'), ('Zermatt, Switzerland', 7.75, 46.02, 'm'), ('Chamonix, France', 6.87, 45.92, 'm'), ('Tromsø, Norway', 18.96, 69.65, 'm'), ('Whistler, Canada', -122.95, 50.12, 'm'), ('Aspen, Colorado', -106.82, 39.19, 'm')]
# Plain names for conflicts whose first link on Wikipedia's list is a broad or ambiguous page
CONFLICT = {'Arab–Israeli conflict': ('Israel, Gaza, Lebanon and Iran', 34.6, 31.6), 'Myanmar conflict': ('Myanmar civil war', 95.9, 21), 'Sudanese Civil War': ('Sudan and South Sudan', 30.5, 14.5), 'Congolese Civil War': ('Eastern DR Congo', 28.9, -1.4),
            'War in the Sahel': ('The Sahel: Mali, Burkina Faso, Niger', -1.5, 14.5), 'Russo-Ukrainian war': ('Russia and Ukraine', 36.3, 48.6), 'Yemeni civil war': ('Yemen', 45, 15.3), 'Timeline of Kurdish uprisings': ('Kurdish conflicts', 43.5, 37.1),
            'Kashmir conflict': ('Kashmir conflict', 75.3, 33.9), 'Papua conflict': ('Papua conflict', 138.5, -4.3), 'Cabinda War': ('Cabinda, Angola', 12.5, -5.1), 'Insurgency in Cabo Delgado': ('Cabo Delgado, Mozambique', 39.5, -12.3),
            'Cross border attacks in Sabah': ('Sabah border attacks', 118.3, 5.2), 'Casamance conflict': ('Casamance, Senegal', -15.6, 12.9), 'Nagorno-Karabakh conflict': ('Armenia and Azerbaijan border', 46.3, 39.9),
            'Wars in the Caucasus': ('North Caucasus', 45.7, 43.2), 'Southern Thailand insurgency': ('Southern Thailand insurgency', 101.3, 6.5), 'Brazilian drug war': ('Gang violence in Brazil', -43.3, -22.8), 'Mexican drug war': ('Drug cartel violence in Mexico', -104.5, 24),
            'Honduran gang crackdown': ('Gang crackdown in Honduras', -86.9, 14.9), 'Operation Yukthiya': ('Crime crackdown in Sri Lanka', 80.7, 7.6)}


def conflicts_in(wiki):
    """Rows of Wikipedia's list of ongoing armed conflicts: name, place, start year and deaths counted in the two latest years."""
    out, years = [], [int(y) for y in re.findall(r'!\s*data-sort-type="number"\s*\|\s*(20\d\d) fatalities', wiki)[:2]]
    if len(years) != 2:
        raise ValueError('conflict table changed')
    parts = re.split(r'\n===\s*((?:Major wars|Minor wars|Conflicts|Skirmishes)[^=]*?)\s*===', wiki)
    for level, part in enumerate(parts[2::2]):
        part = re.sub(r'(?is)<ref[^>/]*/>|<ref.*?</ref>|<!--.*?-->', '', part.split('\n|}')[0])
        for _ in range(3):  # citations can hold other templates
            part = re.sub(r'(?i)\{\{\s*(?:cite|efn|sfn|refn)[^{}]*\}\}', '', part)
        for row in re.split(r'\n\|-[^\n]*', part)[2:]:
            cells = re.split(r'\n\|(?![-}])', '\n' + row.strip())[1:]
            if len(cells) < 7:
                continue
            links = re.findall(r'\[\[([^\]|#]+)', cells[1])
            n = [re.search(r'\{\{nts\|([\d,]+)', c) or re.match(r'\D{0,12}([\d,]+)', c) for c in cells[-2:]]
            since, where = re.search(r'\b(1[89]\d\d|20\d\d)\b', cells[0]), [text(f, 40) for f in re.findall(r'(?i)\{\{flag\w*\|([^}|]+)', cells[3])]
            if not links or not where:
                continue
            page = links[0].strip()
            plain = re.sub(r'\s*\([^)]*\)$', '', page)
            name, lon, lat = CONFLICT.get(plain, (re.sub(r'^(Terrorism|Communal conflicts|Ethnic violence|Ethnic conflict|Factional violence) in ', 'Armed violence in ', re.sub(r'^Timeline of terrorism in', 'Armed violence in', plain)), None, None))
            out.append({'id': re.sub(r'[^a-z0-9]+', '-', plain.lower())[:50].strip('-'), 'name': text(name, 70), 'page': page[:120], 'level': level, 'since': int(since[1]) if since else None, 'p': [lon, lat] if lon else None,
                        'where': where[:12], 'dead': [int(m[1].replace(',', '') or 0) if m else None for m in n],
                        'parts': [text(re.sub(r'\s*\([^)]*\)$', '', x), 70) for x in dict.fromkeys(links[1:7])]})
    if len(out) < 15:
        raise ValueError('conflict table changed')
    return {'years': years, 'rows': out[:80]}


class CurrentEvents(HTMLParser):
    """Reads one day of Wikipedia's Current events portal into topic, story, summary and source link."""
    def __init__(self):
        super().__init__()
        self.items, self.topic, self.stack, self.bold, self.link, self.depth, self.on = [], '', [], None, None, 0, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'div':
            if self.on:
                self.depth += 1
            elif 'current-events-content' in (a.get('class') or '').split():
                self.on, self.depth = True, 1
        if not self.on:
            return
        if tag == 'b' and not self.stack:
            self.bold = ''
        elif tag == 'li':
            if self.stack:
                self.stack[-1]['leaf'] = False
            self.stack.append({'text': '', 'leaf': True, 'url': '', 'src': ''})
        elif tag == 'a' and self.stack and 'external' in (a.get('class') or '') and re.match(r'https?://', a.get('href') or ''):
            self.link = [a['href'], '']

    def handle_endtag(self, tag):
        if not self.on:
            return
        if tag == 'div':
            self.depth -= 1
            self.on = self.depth > 0
        elif tag == 'b' and self.bold is not None:
            self.topic, self.bold = text(self.bold, 50), None
        elif tag == 'a' and self.link:
            if not self.stack[-1]['url']:
                self.stack[-1]['url'], self.stack[-1]['src'] = self.link[0][:600], text(self.link[1].strip('() '), 40)
            self.link = None
        elif tag == 'li' and self.stack:
            x = self.stack.pop()
            body = text(x['text'], 420)
            if x['leaf'] and len(body) > 30 and x['url']:
                self.items.append({'topic': self.topic, 'head': text(self.stack[-1]['text'], 90) if self.stack else '',
                                   'text': body, 'url': x['url'], 'src': x['src']})

    def handle_data(self, data):
        if self.bold is not None:
            self.bold += data
        elif self.link:
            self.link[1] += data
        elif self.stack and self.on:
            self.stack[-1]['text'] += data


class Budget:
    """Token bucket that keeps plane lookups under adsb.lol's 500 a day for one address."""
    def __init__(self, burst=40, every=190.0):
        self.burst, self.every, self.tokens, self.at, self.paused = burst, every, float(burst), time.monotonic(), 0.0

    def take(self):
        now = time.monotonic()
        self.tokens = min(self.burst, self.tokens + (now - self.at) / self.every)
        self.at = now
        if now < self.paused or self.tokens < 1:
            return False
        self.tokens -= 1
        return True


class Feeds:
    def __init__(self, get=None):
        self.cache, self.locks, self.failed, self.budget = {}, {}, {}, Budget()
        self.heads, self.read, self.headline_task = {}, {}, None
        self.air_key = os.environ.get('DATA_GOV_IN_KEY', '').strip()  # free key from data.gov.in, needed for India's official air quality
        self.plane_key = os.environ.get('ADSB_LOL_KEY', '').strip()  # optional free key from adsb.lol, 1,000 lookups a day
        if self.plane_key:
            self.budget = Budget(40, 92.0)
        self.get = get or self._get

    async def _get(self, url):
        slow = 'nwdp.nwic.gov.in' in url or 'data.gov.in' in url  # the portal searches hundreds of thousands of rows
        async with httpx.AsyncClient(timeout=httpx.Timeout(45 if slow else 10, connect=8), headers=HEADERS, follow_redirects=False) as c:
            async with c.stream('GET', url, headers={'x-api-key': self.plane_key} if self.plane_key and url.startswith('https://api.adsb.lol/') else None) as r:
                if r.status_code == 429 and 'adsb.lol' in url:
                    wait = r.headers.get('retry-after', '')
                    self.budget.paused = time.monotonic() + (min(int(wait), 86400) if wait.isdigit() else 900)
                r.raise_for_status()
                body = bytearray()
                async for part in r.aiter_bytes():
                    body += part
                    if len(body) > MAX_BYTES:
                        raise ValueError('feed too large')
        if urlsplit(url).path.endswith('.gz'):
            d = zlib.decompressobj(31)
            return d.decompress(bytes(body), 4 * MAX_BYTES).decode('utf-8', 'replace')
        return body.decode('utf-8', 'replace') if urlsplit(url).path.endswith(('.csv', '.txt')) else json.loads(bytes(body))

    async def cached(self, key, ttl, make, allow=lambda: True, keep=1800):
        """Return (data, age in seconds), or (None, None) when there is nothing recent enough to show."""
        async with self.locks.setdefault(key, asyncio.Lock()):
            hit, now = self.cache.get(key), time.monotonic()
            if (not hit or now - hit[1] > ttl) and now - self.failed.get(key, -1e9) > 45 and allow():
                try:
                    hit = (await make(), time.monotonic())
                    self.cache[key] = hit
                except Exception as e:
                    self.failed[key] = time.monotonic()
                    log.warning('live feed %s unavailable: %s', key, type(e).__name__)
            age = time.monotonic() - hit[1] if hit else None
            return (hit[0], round(age)) if hit and age <= keep else (None, None)

    async def quakes(self):
        d = await self.get('https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson')
        out = []
        for f in d['features']:
            p, c = f['properties'], f['geometry']['coordinates']
            at, mag = point(c[0], c[1]), num(p.get('mag'))
            if at and mag is not None and p.get('type') == 'earthquake':
                out.append({'id': text(f.get('id')), 'p': at, 'mag': round(mag, 1), 'km': round(num(c[2]) or 0),
                            'place': text(p.get('place'), 90), 't': int(p['time']), 'tsunami': bool(p.get('tsunami'))})
        return sorted(out, key=lambda q: -q['t'])[:40]

    async def hazards(self):
        d = await self.get('https://www.gdacs.org/gdacsapi/api/events/geteventlist/EVENTS4APP')
        out = []
        for f in d['features']:
            p, c = f['properties'], f['geometry']['coordinates']
            at = point(c[0], c[1])
            if at and p.get('eventtype') in HAZARDS and str(p.get('iscurrent')).lower() == 'true':
                out.append({'id': '%s%s' % (p['eventtype'], text(p.get('eventid'), 20)), 'p': at, 'kind': HAZARDS[p['eventtype']],
                            'name': text(p.get('eventname') or '', 40), 'country': text(p.get('country'), 60),
                            'level': text(p.get('alertlevel'), 10).lower(), 'from': text(p.get('fromdate'), 19),
                            'to': text(p.get('todate'), 19), 'size': text((p.get('severitydata') or {}).get('severitytext'), 90)})
        rank = {'red': 0, 'orange': 1}
        out.sort(key=lambda h: h['to'], reverse=True)
        out.sort(key=lambda h: rank.get(h['level'], 2))
        return out[:80]

    async def news(self):
        """Today and the two days before, newest first. Text is CC BY-SA, credited on the page."""
        out, day = [], datetime.datetime.now(datetime.timezone.utc).date()
        for back in range(3):
            d = day - datetime.timedelta(days=back)
            page = '%d_%s_%d' % (d.year, d.strftime('%B'), d.day)
            r = await self.get('https://en.wikipedia.org/w/api.php?action=parse&page=Portal:Current_events/' + page + '&prop=text&format=json&formatversion=2')
            if 'parse' in r:  # a new day has no page until someone writes it
                p = CurrentEvents()
                p.feed(r['parse']['text'])
                out += [{'day': d.isoformat(), **x} for x in p.items]
        if not out:
            raise ValueError('no stories')
        return out[:90]

    async def headlines(self):
        """Read the newest minutes of GDELT's public article list and keep English headlines about sudden events for 6 hours."""
        now = int(time.time() // 60)
        # files arrive in the minutes after each quarter hour; newest first, so the latest news shows before the back-fill ends
        todo = [m for m in range(now - 1, now - 181, -1) if m % 15 < 7 and m not in self.read]
        gate = asyncio.Semaphore(4)

        async def one(m):
            async with gate:
                try:
                    body = await self.get(GAL % time.strftime('%Y%m%d%H%M', time.gmtime(m * 60)))
                except httpx.HTTPStatusError as e:
                    if e.response.status_code == 404 and now - m > 20:
                        self.read[m] = 0  # that minute had no articles
                    return
                except (httpx.HTTPError, OSError, ValueError, zlib.error):
                    return
            for line in body.splitlines():
                try:
                    a = json.loads(line)
                except ValueError:
                    continue
                title, link = text(a.get('title'), 200), str(a.get('url') or '')
                if a.get('lang') == 'en' and len(title) > 24 and NEWSY.search(title) and re.match(r'https?://', link) and len(link) < 500 \
                        and str(a.get('date') or '')[:10] >= time.strftime('%Y-%m-%d', time.gmtime(m * 60 - 86400)):
                    image = str(a.get('image') or '')
                    if not re.match(r'https://[\w.-]+/', image) or len(image) > 400 or PLAIN.search(image):
                        image = ''
                    self.heads.setdefault(re.sub(r'\W+', '', title.lower())[:90], [title, link, text(a.get('domain'), 60), m * 60000, image])
            self.read[m] = 1
        await asyncio.gather(*(one(m) for m in todo))
        self.heads = {k: v for k, v in self.heads.items() if v[3] > (now - 360) * 60000}
        self.read = {m: v for m, v in self.read.items() if m > now - 200}
        if not self.heads:
            raise ValueError('no headlines')
        return True

    async def cams(self):
        """Public still cameras whose picture address changes: NOAA ocean buoys and Singapore roads."""
        async def buoys():
            out = []
            for x in await self.get('https://www.ndbc.noaa.gov/buoycams.php'):
                at, m = point(x.get('lng'), x.get('lat')), re.fullmatch(r'\w{2,8}_(\d{4})_(\d\d)_(\d\d)_(\d\d)(\d\d)\.jpg', str(x.get('img') or ''))
                if at and m and re.fullmatch(r'\w{3,8}', str(x.get('id'))):
                    t = datetime.datetime(*map(int, m.groups()), tzinfo=datetime.timezone.utc).timestamp()
                    if time.time() - t < 6 * 3600:
                        out.append({'k': 'buoy', 'id': x['id'], 'n': 'Ocean buoy ' + x['id'], 'p': at, 't': round(t * 1000),
                                    'u': 'https://www.ndbc.noaa.gov/images/buoycam/' + x['img']})
            return out

        async def singapore():
            d, out = (await self.get('https://api.data.gov.sg/v1/transport/traffic-images'))['items'][0], []
            for c in d['cameras']:
                at = point(c['location'].get('longitude'), c['location'].get('latitude'))
                if at and c.get('camera_id') in SG_CAMS and str(c.get('image')).startswith('https://images.data.gov.sg/'):
                    out.append({'k': 'city', 'id': 'sg' + c['camera_id'], 'n': SG_CAMS[c['camera_id']], 'p': at, 'u': c['image'],
                                't': round(datetime.datetime.fromisoformat(c['timestamp']).timestamp() * 1000)})
            return out
        got = [x for part in await asyncio.gather(buoys(), singapore(), return_exceptions=True) if isinstance(part, list) for x in part]
        if not got:
            raise ValueError('no cameras')
        return got

    async def warnings(self):
        """US National Weather Service tornado, storm and winter warnings, one line per state and type."""
        d = await self.get('https://api.weather.gov/alerts/active?' + urlencode({'status': 'actual', 'event': ','.join(WARNINGS)}, quote_via=quote))
        got = {}
        for f in d['features']:
            p = f['properties']
            kind = WARNINGS.get(p.get('event'))
            for st in {u[:2] for u in (p.get('geocode') or {}).get('UGC') or []} if kind else ():
                if st in STATES:
                    x = got.setdefault((st, p['event']), {'id': st + p['event'].replace(' ', ''), 'kind': kind, 'event': p['event'], 'state': STATES[st][0],
                                                          'p': [float(STATES[st][1]), float(STATES[st][2])], 'areas': [], 'ends': ''})
                    x['areas'] += [a for a in dict.fromkeys(text(a, 60) for a in str(p.get('areaDesc') or '').split(';')) if a not in x['areas']]
                    x['ends'] = max(x['ends'], text(p.get('ends') or p.get('expires'), 25))
        order = list(WARNINGS)
        return [{**x, 'areas': x['areas'][:6], 'more': max(0, len(x['areas']) - 6)} for x in sorted(got.values(), key=lambda x: (order.index(x['event']), x['state']))][:40]

    async def sky(self, places):
        """Current conditions from MET Norway (CC BY 4.0) for (name, lon, lat, ...) places, a few at a time."""
        gate = asyncio.Semaphore(5)

        async def one(name, lon, lat, *kind):
            async with gate:
                d = await self.get('https://api.met.no/weatherapi/locationforecast/2.0/compact?lat=%.2f&lon=%.2f' % (lat, lon))
            now = d['properties']['timeseries'][0]['data']
            i, n = now['instant']['details'], now.get('next_1_hours') or now.get('next_6_hours') or {}
            return {'name': name, 'p': [lon, lat], 'c': round(i['air_temperature']), 'wind': round(i['wind_speed'] * 3.6), 'wet': round(i['relative_humidity']),
                    'sky': re.sub(r'[^a-z]', '', str((n.get('summary') or {}).get('symbol_code', '')).split('_')[0])[:40], 'mm': num((n.get('details') or {}).get('precipitation_amount')) or 0, **({'at': kind[0]} if kind else {})}
        got = await asyncio.gather(*(one(*c) for c in places), return_exceptions=True)
        out = [x for x in got if isinstance(x, dict)]
        if len(out) < 5:
            raise ValueError('weather unavailable')
        return out

    async def weather(self):
        return await self.sky(CITIES)

    async def rivers(self):
        """Level and flow at big-river gauges from six national services. One service failing leaves the rest."""
        when = lambda v: int(datetime.datetime.fromisoformat(str(v).replace('Z', '+00:00')).timestamp() * 1000)
        by = {}
        for g in GAUGES:
            by.setdefault(g[5], []).append(g)

        async def us():
            d, o = await self.get('https://waterservices.usgs.gov/nwis/iv/?' + urlencode({'format': 'json', 'sites': ','.join(g[6] for g in by['us']), 'parameterCd': '00065,00060'})), {}
            for t in d['value']['timeSeries']:
                v = (t['values'][0]['value'] or [None])[-1]
                x = float(v['value']) if v else -1
                if x > 0:
                    y = o.setdefault(t['sourceInfo']['siteCode'][0]['value'], {})
                    flow = t['variable']['variableCode'][0]['value'] == '00060'
                    y['q' if flow else 'm'] = round(x * (.0283168 if flow else .3048), 2)
                    y['t'] = when(v['dateTime'])
            return o

        async def ca(code):
            f = (await self.get('https://api.weather.gc.ca/collections/hydrometric-realtime/items?STATION_NUMBER=%s&limit=1&sortby=-DATETIME&f=json' % code))['features'][0]['properties']
            return {code: {'m': num(f.get('LEVEL')), 'q': num(f.get('DISCHARGE')), 't': when(f['DATETIME'])}}

        async def uk(code):
            d = (await self.get('https://environment.data.gov.uk/flood-monitoring/id/stations/' + code))['items']
            v = max((m['latestReading'] for m in d['measures'] if m.get('parameter') == 'level' and isinstance(m.get('latestReading'), dict)), key=lambda x: x['dateTime'])
            s = d.get('stageScale') or {}
            hi, lo = num(s.get('typicalRangeHigh')), num(s.get('typicalRangeLow'))
            return {code: {'m': num(v['value']), 't': when(v['dateTime']), 'st': None if hi is None or lo is None else 'high' if v['value'] > hi else 'low' if v['value'] < lo else 'normal'}}

        async def fr(code):
            y = {}
            for x in (await self.get('https://hubeau.eaufrance.fr/api/v2/hydrometrie/observations_tr?code_entite=%s&grandeur_hydro=Q,H&size=40&fields=date_obs,resultat_obs,grandeur_hydro' % code))['data']:
                k = {'Q': 'q', 'H': 'm'}.get(x['grandeur_hydro'])
                if k and k not in y and num(x['resultat_obs']) is not None:
                    y[k] = round(x['resultat_obs'] / 1000, 2)
                    y['t'] = max(y.get('t', 0), when(x['date_obs']))
            return {code: y}

        async def de():
            o = {}
            for x in await self.get('https://www.pegelonline.wsv.de/webservices/rest-api/v2/stations.json?' + urlencode({'ids': ','.join(g[6] for g in by['de']), 'includeTimeseries': 'true', 'includeCurrentMeasurement': 'true'}, quote_via=quote)):
                y = o.setdefault(x['shortname'], {})
                for t in x['timeseries']:
                    c = t.get('currentMeasurement') or {}
                    k = {'W': 'm', 'Q': 'q', 'WT': 'c'}.get(t['shortname'])
                    if k and num(c.get('value')) is not None:
                        y[k] = round(c['value'] / 100, 2) if k == 'm' else c['value']
                        y['t'] = max(y.get('t', 0), when(c['timestamp']))
                        if k == 'm' and c.get('stateMnwMhw') in ('low', 'normal', 'high'):
                            y['st'] = c['stateMnwMhw']
            return o

        async def pl():
            o, want = {}, {g[6] for g in by['pl']}
            for x in await self.get('https://danepubliczne.imgw.pl/api/data/hydro/'):
                if x.get('id_stacji') in want and x.get('stan_wody'):
                    m, warn = float(x['stan_wody']) / 100, float(x.get('stan_ostrzegawczy') or 9999) / 100
                    o[x['id_stacji']] = {'m': m, 'q': float(x['przeplyw']) if x.get('przeplyw') else None, 't': when(x['stan_wody_data_pomiaru'].replace(' ', 'T') + '+00:00'), 'st': 'high' if m >= warn else None}
            return o

        got, seen = await asyncio.gather(us(), de(), pl(), *(ca(g[6]) for g in by['ca']), *(uk(g[6]) for g in by['uk']), *(fr(g[6]) for g in by['fr']), return_exceptions=True), {}
        for x in got:
            if isinstance(x, dict):
                seen.update(x)
        now, out = time.time() * 1000, []
        for rid, river, place, lon, lat, src, code in GAUGES:
            x = seen.get(code) or {}
            if x.get('t') and -36e5 < now - x['t'] < 2 * 864e5 and (x.get('m') is not None or x.get('q')):  # a frozen or broken gauge goes quiet
                out.append({'id': rid, 'river': river, 'place': place, 'p': [float(lon), float(lat)], 'src': src, 'code': code, 'm': x.get('m'), 'q': x.get('q') or None, 'c': x.get('c'), 'st': x.get('st'), 't': min(x['t'], int(now))})
        if not out:
            raise ValueError('no river gauges')
        return out

    async def ocean(self):
        """Newest report from each NOAA buoy: wave height, sea temperature and wind."""
        out, now = [], datetime.datetime.now(datetime.timezone.utc)
        for line in (await self.get('https://www.ndbc.noaa.gov/data/latest_obs/latest_obs.txt')).splitlines():
            v = line.split()
            if line.startswith('#') or len(v) < 20:
                continue
            try:
                f = lambda i: None if v[i] == 'MM' else float(v[i])
                at, age = point(float(v[2]), float(v[1])), (now - datetime.datetime(*map(int, v[3:8]), tzinfo=datetime.timezone.utc)).total_seconds()
                wave, sea, wind = f(11), f(18), f(9)
            except ValueError:
                continue
            if at and -3600 < age < 21600 and (wave is not None or sea is not None) and not (wave or 0) > 25 and not (sea is not None and not -3 < sea < 38):
                out.append([*at, v[0][:8], wave, sea, None if wind is None else round(wind * 3.6), max(0, round(age / 60))])
        if len(out) < 20:
            raise ValueError('no buoys')
        return out[:900]

    async def ice(self):
        """Daily sea ice extent at both poles against the 1981 to 2010 average (NSIDC), and weather at polar and snowy places."""
        async def pole(hemi, letter):
            base = 'https://noaadata.apps.nsidc.org/NOAA/G02135/%s/daily/data/%s_seaice_extent_' % (hemi, letter)
            d, c = await asyncio.gather(self.get(base + 'daily_v4.0.csv'), self.get(base + 'climatology_1981-2010_v4.0.csv'))
            usual = {int(r[0]): float(r[1]) for r in (x.split(',') for x in c.splitlines()) if r[0].strip().isdigit()}
            days = [(datetime.date(int(r[0]), int(r[1]), int(r[2])), float(r[3])) for r in (x.split(',', 5) for x in d.splitlines()[-430:]) if r[0].strip().isdigit() and float(r[3]) > 0]
            last, norm = days[-1], lambda d_: usual[min(d_.timetuple().tm_yday, 365)]
            year = [x for x in days if (last[0] - x[0]).days <= 364]
            ago = min(days, key=lambda x: abs((last[0] - x[0]).days - 365))
            return {'day': last[0].isoformat(), 'now': round(last[1], 2), 'usual': round(norm(last[0]), 2), 'ago': round(ago[1], 2), 'line': [[x[0].isoformat(), round(x[1], 2), round(norm(x[0]), 2)] for x in year[::-7][::-1]]}
        n, s_, spots = await asyncio.gather(pole('north', 'N'), pole('south', 'S'), self.sky(COLD), return_exceptions=True)
        ok = lambda x, k: x if isinstance(x, k) else None
        if not any(ok(x, (dict, list)) for x in (n, s_, spots)):
            raise ValueError('no ice data')
        return {'n': ok(n, dict), 's': ok(s_, dict), 'spots': ok(spots, list) or []}

    async def conflicts(self):
        d = await self.get('https://en.wikipedia.org/w/api.php?action=parse&page=List_of_ongoing_armed_conflicts&prop=wikitext&format=json&formatversion=2')
        return conflicts_in(d['parse']['wikitext'])

    async def air(self):
        """PM2.5 from open citizen sensors by city, plus India's official station index when a data.gov.in key is set."""
        async def world():
            near = {c[0]: [] for c in DUST}
            for x in await self.get('https://data.sensor.community/static/v2/data.dust.min.json'):
                where = x.get('location') or {}
                if where.get('indoor'):
                    continue
                la, lo = float(where['latitude']), float(where['longitude'])
                for name, lon, lat in DUST:
                    if abs(la - lat) < .22 and abs(lo - lon) < .32:
                        near[name] += [float(v['value']) for v in x['sensordatavalues'] if v.get('value_type') == 'P2' and 0 < float(v['value']) < 900]
            return [{'name': n, 'p': [lon, lat], 'pm': round(statistics.median(near[n])), 'n': len(near[n])} for n, lon, lat in DUST if len(near[n]) >= 4]

        async def india():
            if not self.air_key:
                return []
            d = await self.get('https://api.data.gov.in/resource/3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69?' + urlencode({'api-key': self.air_key, 'format': 'json', 'limit': 6000}))
            got = {}
            for x in d['records']:
                v, at = str(x.get('avg_value')), point(float(x.get('longitude') or 999), float(x.get('latitude') or 999))
                if v.isdigit() and at:
                    s = got.setdefault(x['station'], {'name': text(re.sub(r',[^,]*$| - \w+$', '', x['station']), 50), 'city': text(x.get('city'), 40).replace('_', ' '), 'state': text(x.get('state'), 40).replace('_', ' '),
                                                      'p': at, 'aqi': 0, 'by': '', 'k': 0, 'at': text(x.get('last_update'), 20)})
                    s['k'] += 1
                    if int(v) > s['aqi']:
                        s['aqi'], s['by'] = int(v), text(x.get('pollutant_id'), 10)
            return sorted((s for s in got.values() if s['k'] >= 3 and 0 < s['aqi'] <= 500), key=lambda s: -s['aqi'])

        a, b = await asyncio.gather(world(), india(), return_exceptions=True)
        a, b = (x if isinstance(x, list) else [] for x in (a, b))
        if not a and not b:
            raise ValueError('air quality unavailable')
        return {'world': sorted(a, key=lambda x: -x['pm']), 'india': b[:900]}

    async def ai(self):
        """AI headlines readers voted up on Hacker News in the last three days, and open models trending on Hugging Face."""
        since = int(time.time()) - 3 * 86400
        q = urlencode({'tags': 'story', 'numericFilters': 'points>80,created_at_i>%d' % since, 'hitsPerPage': 200,
                       'attributesToRetrieve': 'title,url,points,num_comments,created_at_i,objectID', 'attributesToHighlight': 'none'})
        got = await asyncio.gather(self.get('https://hn.algolia.com/api/v1/search?' + q),
                                   self.get('https://huggingface.co/api/models?sort=trendingScore&direction=-1&limit=30'), return_exceptions=True)
        news, models = [], []
        for h in got[0]['hits'] if isinstance(got[0], dict) else []:
            url, title = str(h.get('url') or ''), text(h.get('title'), 140)
            host = (urlsplit(url).hostname or '').removeprefix('www.') if url.startswith('https://') else ''
            if host and AI_WORDS.search(title) and host not in SOCIAL and num(h.get('points')):
                news.append({'id': text(h['objectID'], 12), 'title': title, 'url': url[:500], 'host': host[:60], 'points': int(h['points']),
                             'talk': int(num(h.get('num_comments')) or 0), 't': int(h['created_at_i']) * 1000})
        for m in got[1] if isinstance(got[1], list) else []:
            if MODEL.match(str(m.get('id'))) and not m.get('private') and not ADULT.search(json.dumps([m['id'], m.get('tags')])):
                models.append({'id': m['id'], 'likes': int(num(m.get('likes')) or 0), 'task': text(m.get('pipeline_tag'), 40), 'day': text(m.get('createdAt'), 10)})
        if not news and not models:
            raise ValueError('no AI stories')
        news.sort(key=lambda n: -n['points'])
        once = set()  # the same headline is often posted twice
        news = [n for n in news if not (n['title'].lower() in once or once.add(n['title'].lower()))]
        return {'news': news[:30], 'models': models[:12]}

    async def water(self, city):
        """Latest depth to water at each telemetry well, in metres below ground, leaving out readings that cannot be right."""
        name, lon, lat, sources, old = WATER[city]
        today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30))).date()

        async def rows(resource, districts, days):
            f = {'Data Acquisition Time': [d.strftime('%d-%m-%Y 00:00') for d in days], **({'District': districts} if districts else {})}
            q = urlencode({'resource_id': resource, 'limit': 8000, 'fields': 'Station,District,Data Acquisition Time,' + DEPTH, 'filters': json.dumps(f)}, quote_via=quote)
            d = await self.get(NWDP + q)
            return [((text(x['Station']), text(x.get('District'), 40)), datetime.datetime.strptime(x['Data Acquisition Time'][:10], '%d-%m-%Y').date(), float(x[DEPTH]))
                    for x in d['result']['records'] if x.get('Station') and re.fullmatch(r'-?\d+(\.\d+)?', str(x.get(DEPTH)))]

        wells = {}
        for got in await asyncio.gather(*(rows(r_, d_, [today - datetime.timedelta(days=i) for i in range(10 if city == 'hyderabad' else 5)]) for r_, d_ in sources)):
            sign = -1 if sum(v < 0 for _, _, v in got) * 2 >= len(got) else 1  # most states file depth as negative, Delhi as positive
            for station, day, v in got:
                wells.setdefault(station, {})[day] = v * sign
        before = {}
        if old:
            try:
                for station, day, v in await rows(old[0], old[1], [today - datetime.timedelta(days=365 + i) for i in range(3)]):
                    before.setdefault(station[0], -v)
            except Exception:
                log.warning('live feed water: no readings from last year')
        out = []
        for (station, district), by_day in wells.items():
            day = max(by_day)
            m, last, first = by_day[day], before.get(station), by_day[min(by_day)]
            if not 0.05 < m <= (60 if city == 'hyderabad' else 150) or m == 1 or abs(m - first) > 10 or (last is not None and abs(m - last) > 20):
                continue
            place = AREAS.get(station) if city == 'hyderabad' else (re.sub(r'\s+', ' ', re.sub(r'(?i)[ -]*\(?\bpz\b\)?|_\d+$|\(5hallow\)|[ -]+pz(?=_)', '', station)).strip(' _-'), None, None)
            if place and city != 'hyderabad':
                n = re.sub(r'\([^)]*$', '', place[0]).strip(' _-,')
                for end in (name, district, 'taluk', 'ow', 'ew', 'pz'):  # names repeat the district and state at the end
                    n = re.sub(r'(?i)[ _-]+%s$' % re.escape(end), '', n).strip(' _-,') if end else n
                place = (n.title() if n.isupper() or n.islower() else n, None, None)
            if place and place[0]:
                out.append({'name': place[0], 'd': None if city == 'hyderabad' else district.title(), 'p': [place[1], place[2]] if place[1] else None, 'm': round(m, 1), 'day': day.isoformat(),
                            'yr': round(m - last, 1) if last is not None and 0.05 < last <= 60 else None})
        if not out:
            raise ValueError('no wells')
        out.sort(key=lambda x: -x['m'])
        return {'wells': out[:700], 'median': round(statistics.median(x['m'] for x in out), 1), 'day': max(x['day'] for x in out)}

    async def station(self):
        t = int(time.time())
        d = await self.get('https://api.wheretheiss.at/v1/satellites/25544/positions?units=kilometers&timestamps='
                           + ','.join(str(t + 60 * i) for i in range(-3, 7)))
        out = [[int(x['timestamp']), *point(x['longitude'], x['latitude'])] for x in d]
        return {'path': sorted(out), 'km': round(d[3]['altitude']), 'kmh': round(d[3]['velocity'])}

    async def vessels(self):
        d = await self.get('https://meri.digitraffic.fi/api/ais/v1/vessels')
        return {v['mmsi']: (text(v.get('name'), 24), v['shipType'] // 10, text(v.get('destination'), 24))
                for v in d if isinstance(v.get('shipType'), int) and 60 <= v['shipType'] < 90}

    async def ships(self):
        """Passenger ships, cargo ships and tankers under way. Smaller and private boats are left out."""
        names, _ = await self.cached('vessels', 3600, self.vessels, keep=86400)
        if not names:
            raise ValueError('no ship register')
        d, now, out = await self.get('https://meri.digitraffic.fi/api/ais/v1/locations'), time.time() * 1000, []
        for f in d['features']:
            p, who = f['properties'], names.get(f.get('mmsi'))
            at, speed, course, seen = point(*f['geometry']['coordinates'][:2]), num(p.get('sog')), num(p.get('cog')), num(p.get('timestampExternal'))
            if who and at and speed is not None and course is not None and seen and 0.5 < speed < 60 and now - seen < 1_200_000:
                out.append([*at, round(speed, 1), round(course % 360), who[0], who[1], who[2], round((now - seen) / 1000)])
        return out[:1500]

    async def planes(self, hub):
        """Airline flights only. Private, business and military aircraft are left out on purpose."""
        _, lat, lon = HUBS[hub]
        d, out = await self.get('https://api.adsb.lol/v2/point/%s/%s/250' % (lat, lon)), []
        for a in d.get('ac') or []:
            at, name = point(a.get('lon'), a.get('lat')), text(a.get('flight'), 9)
            speed, track, seen = num(a.get('gs')), num(a.get('track')), num(a.get('seen_pos')) or 0
            if at and speed and track is not None and seen < 90 and a.get('alt_baro') != 'ground' and AIRLINE.match(name) \
                    and a.get('category') in ('A3', 'A4', 'A5') and not int(a.get('dbFlags') or 0) & 1:
                out.append([*at, round(speed), round(track), name, text(a.get('t'), 4), round(num(a.get('alt_baro')) or 0), round(seen)])
        return out[:900]


def attach_world_live_feeds(app, feeds=None):
    feeds = feeds or Feeds()

    def reply(body, seconds):
        return JSONResponse(body, headers={'Cache-Control': 'public, max-age=%d' % seconds, 'X-Content-Type-Options': 'nosniff'})

    async def world():
        jobs = (('quakes', 90, feeds.quakes), ('hazards', 600, feeds.hazards), ('station', 240, feeds.station), ('ships', 120, feeds.ships), ('news', 600, feeds.news), ('warnings', 180, feeds.warnings))
        got = await asyncio.gather(*(feeds.cached(k, ttl, make, keep={'station': 420, 'news': 21600}.get(k, 1200)) for k, ttl, make in jobs))
        return reply({'now': round(time.time() * 1000), **{j[0]: {'data': g[0], 'age': g[1]} for j, g in zip(jobs, got)}}, 30)

    async def planes(hub: str):
        hubs = list(HUBS)
        key = hubs[int(time.time() // 600) % len(hubs)] if hub == 'auto' else hub
        if key not in HUBS:
            return JSONResponse({'error': 'Unknown city'}, status_code=404)
        data, age = await feeds.cached('planes:' + key, 300, lambda: feeds.planes(key), feeds.budget.take, 720)
        name, lat, lon = HUBS[key]
        return reply({'hub': key, 'name': name, 'p': [lon, lat], 'data': data, 'age': age}, 30)

    async def weather():
        data, age = await feeds.cached('weather', 1800, feeds.weather, keep=10800)
        return reply({'data': data, 'age': age}, 300)

    async def air():
        data, age = await feeds.cached('air', 1200, feeds.air, keep=7200)
        return reply({'data': data, 'age': age}, 300)

    async def ai():
        data, age = await feeds.cached('ai', 900, feeds.ai, keep=10800)
        return reply({'data': data, 'age': age}, 300)

    async def water(city: str):
        if city not in WATER:
            return JSONResponse({'error': 'Unknown city'}, status_code=404)
        data, age = await feeds.cached('water:' + city, 10800, lambda: feeds.water(city), keep=172800)
        name, lon, lat = WATER[city][:3]
        return reply({'city': city, 'name': name, 'p': [lon, lat], 'data': data, 'age': age}, 600 if data else 30)

    def simple(key, ttl, keep, make, fresh):
        async def handler():
            data, age = await feeds.cached(key, ttl, make, keep=keep)
            return reply({'data': data, 'age': age}, fresh if data else 30)
        app.add_api_route('/live/api/' + key, handler, methods=['GET'], include_in_schema=False)
    simple('cams', 300, 3600, feeds.cams, 120)

    async def breaking():
        # the first read of the day takes a while, so answer with what is here while one shared task fetches the rest
        if feeds.headline_task is None or feeds.headline_task.done():
            feeds.headline_task = asyncio.create_task(feeds.cached('headlines', 420, feeds.headlines, keep=21600))
        await asyncio.wait({feeds.headline_task}, timeout=8)
        rows = sorted(feeds.heads.values(), key=lambda x: -x[3])[:1200]
        more = not feeds.headline_task.done() or not rows
        return reply({'data': rows or None, 'more': more}, 15 if more else 120)
    app.add_api_route('/live/api/breaking', breaking, methods=['GET'], include_in_schema=False)
    simple('rivers', 900, 10800, feeds.rivers, 300)
    simple('ocean', 1200, 10800, feeds.ocean, 300)
    simple('ice', 3600, 86400, feeds.ice, 600)
    simple('conflicts', 21600, 172800, feeds.conflicts, 1800)
    app.add_api_route('/live/api/weather', weather, methods=['GET'], include_in_schema=False)
    app.add_api_route('/live/api/air', air, methods=['GET'], include_in_schema=False)
    app.add_api_route('/live/api/ai', ai, methods=['GET'], include_in_schema=False)
    app.add_api_route('/live/api/water/{city}', water, methods=['GET'], include_in_schema=False)
    app.add_api_route('/live/api/world', world, methods=['GET'], include_in_schema=False)
    app.add_api_route('/live/api/planes/{hub}', planes, methods=['GET'], include_in_schema=False)
    return feeds
