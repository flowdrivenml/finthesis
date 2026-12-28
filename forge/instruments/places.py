"""Exchanges by their official code, the countries they are in, and continents."""

# Code, the exchange's short name, its country.
_EXCHANGES = """
ARCX|NYSE Arca|United States
ASEX|Athens|Greece
AQXE|Aquis|United Kingdom
BATS|Cboe BZX|United States
BVCA|Caracas|Venezuela
BVMF|B3|Brazil
DSMD|Qatar|Qatar
ETLX|EuroTLX|Italy
MISX|Moscow|Russia
NEOE|Cboe Canada|Canada
OTCM|OTC Markets|United States
ROCO|Taipei Exchange|Taiwan
XAMS|Amsterdam|Netherlands
XASE|NYSE American|United States
XASX|ASX|Australia
XBER|Berlin|Germany
XBKK|Thailand|Thailand
XBOG|Colombia|Colombia
XBOM|BSE|India
XBRU|Brussels|Belgium
XBUD|Budapest|Hungary
XBUE|Buenos Aires|Argentina
XCAI|Egypt|Egypt
XCNQ|Canadian Securities Exchange|Canada
XCOL|Colombo|Sri Lanka
XCSE|Copenhagen|Denmark
XDFM|Dubai|United Arab Emirates
XDUB|Dublin|Ireland
XDUS|Dusseldorf|Germany
XETR|XETRA|Germany
XFKA|Fukuoka|Japan
XFRA|Frankfurt|Germany
XHAM|Hamburg|Germany
XHAN|Hanover|Germany
XHEL|Helsinki|Finland
XHKG|Hong Kong|Hong Kong
XICE|Iceland|Iceland
XIDX|Indonesia|Indonesia
XIST|Istanbul|Turkey
XJPX|Tokyo|Japan
XJSE|Johannesburg|South Africa
XKLS|Malaysia|Malaysia
XKOS|KOSDAQ|South Korea
XKRX|KOSPI|South Korea
XKUW|Kuwait|Kuwait
XLIS|Lisbon|Portugal
XLIT|Vilnius|Lithuania
XLON|London|United Kingdom
XMAD|Madrid|Spain
XMEX|Mexico|Mexico
XMIL|Milan|Italy
XMUN|Munich|Germany
XNAI|Nairobi|Kenya
XNAS|Nasdaq|United States
XNSE|NSE|India
XNYS|New York|United States
XNZE|New Zealand|New Zealand
XOSE|Osaka|Japan
XPHS|Philippines|Philippines
XOSL|Oslo|Norway
XPAR|Paris|France
XPRA|Prague|Czech Republic
XRIS|Riga|Latvia
XSAP|Sapporo|Japan
XSAT|Spotlight|Sweden
XSAU|Saudi|Saudi Arabia
XSES|Singapore|Singapore
XSGO|Santiago|Chile
XSHE|Shenzhen|China
XSHG|Shanghai|China
XSTO|Stockholm|Sweden
XSTU|Stuttgart|Germany
XSWX|SIX|Switzerland
XTAE|Tel Aviv|Israel
XTAI|Taiwan|Taiwan
XTAL|Tallinn|Estonia
XTSE|Toronto|Canada
XTSX|TSX Venture|Canada
XWAR|Warsaw|Poland
XWBO|Vienna|Austria
"""
NAMES: dict[str, str] = {}
COUNTRY: dict[str, str] = {}
for _line in _EXCHANGES.split("\n"):
    if _line:
        _mic, _name, _country = _line.split("|")
        NAMES[_mic], COUNTRY[_mic] = _name, _country

# Where a country has several exchanges, the ones to show first, in order.
HOME = (
    "XNYS", "XNAS", "XASE", "ARCX", "BATS",
    "XETR", "XFRA",
    "XSHG", "XSHE",
    "XNSE", "XBOM",
    "XJPX",
    "XKRX", "XKOS",
    "XTSE", "XTSX", "XCNQ", "NEOE",
    "XTAI", "ROCO",
    "XLON", "XMIL",
)  # fmt: skip
OVER_THE_COUNTER = "OTCM"

CONTINENTS: dict[str, tuple[str, ...]] = {
    "Europe": (
        "Albania", "Andorra", "Austria", "Belarus", "Belgium", "Bosnia and Herzegovina",
        "Bulgaria", "Croatia", "Cyprus", "Czech Republic", "Czechia", "Denmark", "Estonia",
        "Faroe Islands", "Finland", "France", "Germany", "Gibraltar", "Greece", "Guernsey",
        "Hungary", "Iceland", "Ireland", "Isle of Man", "Italy", "Jersey", "Latvia",
        "Liechtenstein", "Lithuania", "Luxembourg", "Malta", "Moldova", "Monaco", "Montenegro",
        "Netherlands", "North Macedonia", "Macedonia", "Norway", "Poland", "Portugal", "Romania", "Russia",
        "Serbia", "Slovakia", "Slovenia", "Spain", "Sweden", "Switzerland", "Ukraine",
        "United Kingdom",
    ),
    "Asia": (
        "Afghanistan", "Armenia", "Azerbaijan", "Bahrain", "Bangladesh", "Cambodia", "China",
        "Georgia", "Hong Kong", "India", "Indonesia", "Iran", "Iraq", "Israel", "Japan",
        "Jordan", "Kazakhstan", "Kuwait", "Kyrgyzstan", "Lebanon", "Macau", "Macao", "Malaysia",
        "Maldives", "Mongolia", "Myanmar", "Nepal", "Oman", "Pakistan", "Philippines", "Qatar",
        "Saudi Arabia", "Singapore", "South Korea", "Sri Lanka", "Syria", "Taiwan", "Thailand",
        "Turkey", "United Arab Emirates", "Uzbekistan", "Vietnam", "Palestine",
    ),
    "North America": (
        "Anguilla", "Antigua and Barbuda", "Bahamas", "Barbados", "Belize", "Bermuda",
        "British Virgin Islands", "Canada", "Cayman Islands", "Costa Rica", "Cuba", "Curacao", "Curaçao", "Sint Maarten",
        "Dominican Republic", "El Salvador", "Greenland", "Guatemala", "Haiti", "Honduras",
        "Jamaica", "Mexico", "Netherlands Antilles", "Nicaragua", "Panama", "Puerto Rico",
        "Saint Kitts and Nevis", "Saint Lucia", "Trinidad and Tobago", "Turks and Caicos Islands",
        "United States", "US Virgin Islands",
    ),
    "South America": (
        "Argentina", "Bolivia", "Brazil", "Chile", "Colombia", "Ecuador", "Falkland Islands",
        "French Guiana", "Guyana", "Paraguay", "Peru", "Suriname", "Uruguay", "Venezuela",
    ),
    "Africa": (
        "Algeria", "Angola", "Botswana", "Burkina Faso", "Cameroon", "Congo", "Republic of the Congo", "Egypt",
        "Ethiopia", "Gabon", "Ghana", "Ivory Coast", "Kenya", "Liberia", "Libya", "Madagascar",
        "Malawi", "Mali", "Mauritania", "Mauritius", "Morocco", "Mozambique", "Namibia", "Niger",
        "Nigeria", "Rwanda", "Senegal", "Seychelles", "Sierra Leone", "South Africa", "Sudan",
        "Tanzania", "Togo", "Tunisia", "Uganda", "Zambia", "Zimbabwe", "Reunion",
    ),
    "Oceania": (
        "Australia", "Fiji", "Marshall Islands", "New Caledonia", "New Zealand",
        "Papua New Guinea", "Samoa", "Vanuatu",
    ),
}  # fmt: skip

# Currencies people know, the most traded first; then the other real ones.
MAJOR = ("USD", "EUR", "JPY", "GBP", "CHF", "AUD", "CAD", "NZD")
KNOWN = frozenset(
    """AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN
    BWP BYN BZD CAD CDF CHF CLP CNH CNY COP CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD
    FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES
    KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR
    MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB
    RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD
    TWD TZS UAH UGX USD UYU UZS VES VND VUV WST XAF XCD XOF XPF YER ZAR ZMW ZWL""".split()
)
