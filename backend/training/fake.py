"""
Made-up people, places, companies and repair jobs for the training work orders.

None of it is real. Names that the hand-made test PDFs in tests/fixtures use are left out on
purpose, so the scorecard's check against those PDFs stays fair.
"""
import random

FIRST = """Aaron Abby Adam Aiden Alejandro Alexis Alicia Amanda Amir Ana Andre Angela Anthony Ariana Ashley Austin
Ben Bianca Blake Brandon Brenda Brianna Bryce Caleb Camila Carlos Carmen Carter Casey Chloe Chris Cody Colton
Daniel Darius Deja Derek Destiny Devin Diego Dylan Elena Eli Elijah Emily Emma Eric Esther Ethan Fatima Felix
Gabriel Grace Hailey Hannah Hector Ian Isaac Isabel Jada Jake Jamal James Jasmine Javier Jenna Jeremy Jesse
Jordan Jose Joshua Julia Justin Kaden Kayla Keisha Kenji Kevin Kim Kyle Laila Landon Lauren Leah Leo Liam
Lily Logan Lucia Madison Malik Marco Mason Maya Megan Mia Miguel Mina Morgan Nadia Natalie Nathan Nina Noah
Olivia Omar Owen Paige Parker Paul Rachel Rafael Reed Riley Rosa Ryan Samuel Sara Sean Sienna Sofia Spencer
Tanner Taylor Teresa Trevor Tyler Valeria Vanessa Victor Wade Wesley Xavier Yusuf Zach Zoe Hoa Minh Priyanka
Arjun Wei Mei Hiroshi Yuki Kwame Ama Tomasz Ingrid Lars Siosaia Mele Keanu Leilani Bao Thanh""".split()

LAST = """Abbott Adams Aguilar Allred Andersen Archuleta Bailey Baker Barlow Bateman Becker Bennett Bingham Blackburn
Bowen Bradshaw Brown Bushman Campbell Cardenas Carlson Carter Castillo Chen Christensen Clark Cook Cox Crandall
Cruz Dahl Daniels Davis Delgado Diaz Dixon Douglas Duran Edwards Ellis Erickson Espinoza Evans Farnsworth
Fernandez Fisher Flores Fonua Foster Fuller Garcia Gardner Gibson Gomez Gonzalez Graham Gray Griffin Hadley
Hall Hansen Harris Hatch Hawkins Henderson Hernandez Hill Holt Howard Hughes Hunt Jacobsen James Jensen Johnson
Jones Keller Kelly Kim Kimball Knight Larsen Lee Lewis Lopez Lund Madsen Martin Martinez Mason Maxwell Merrill
Meyer Miller Mitchell Moreno Morgan Murphy Nelson Nguyen Nielsen Olsen Ortiz Palmer Park Parker Patel Pearson
Perez Peterson Phan Porter Price Ramirez Reed Reyes Richards Rivera Robinson Rodriguez Rogers Romero Ross
Sanchez Sandoval Schmidt Shah Simmons Smith Snow Sorensen Stewart Sullivan Swenson Taylor Thomas Thompson
Torres Tran Tupou Turner Vargas Vu Walker Ward Watson Webb Wells White Williams Wilson Wong Wright Young Zhang""".split()

# People and companies in tests/fixtures and training/test_pack. Kept out so those stay a fair test
FIXTURE_PEOPLE = {"Dana Whitfield", "Luis Ortega", "Priya Raman", "Maria Feld", "Brooke Sorensen",
                  "Tyler Gunnell", "Kendra Holt", "Alyssa Moncur", "Brent Nielsen", "Rosa Villalobos",
                  "Darren Pitcher", "Mike Ostler", "Melissa Tueller", "Dallin Hoopes", "Paul Jeppesen",
                  "Kaylee Jorgensen", "Sione Fifita", "Nicole Lucus", "Christian Campbell", "Shayli Smith"}

COMPANY_HEAD = """Aspen Grove|Bridger|Canyon View|Cache Valley|Cedar Point|Cottonwood|Copper Creek|Desert Sky|Eagle Crest
|Elk Ridge|Evergreen|Falcon|Foothill|Granite Peak|Golden Spike|Harvest Moon|Highland|Horizon|Keystone|Lakeside
|Legacy|Liberty|Lone Pine|Maple Leaf|Meadowbrook|Mesa|Mountain West|Northgate|Oak Hollow|Old Mill|Overland
|Pioneer|Prairie Wind|Quail Run|Red Butte|Ridgeline|River Bend|Rockwell|Sagebrush|Silver Lake|Skyline
|Snowcap|Spring Creek|Stonebridge|Summit|Sunridge|Sycamore|Teton|Timberline|Trailhead|Valley Oak|Wasatch
|Westfield|Whitetail|Willow Creek|Wolf Creek|Alder|Beacon|Blue Spruce|Clearwater|Crossroads|Heritage
|Hillcrest|Ironbridge|Kestrel|Monarch|Pinnacle|Redstone|Sterling|Tamarack|Union|Vista|Bluebird|Logan River""".replace("\n", "").split("|")
COMPANY_TAIL = ["Property Management", "Properties", "Realty", "Rentals", "Rentals LLC", "Residential",
                "Management Group", "Property Group", "Homes", "Property Services", "Real Estate",
                "Property Management, Inc.", "PM", "Management Co.", "Apartments", "Housing", "Leasing & Management"]
FIXTURE_COMPANIES = ("Pinecrest", "Ironwood", "Juniper Ridge", "Bear Lake", "Sage Hollow", "Catalyst",
                     "Blacksmith Fork", "Cherry Peak", "Little Bear", "Sardine Canyon", "Riverwoods", "Gateway",
                     "Highline", "Logan Canyon", "Summit Creek")

VENDORS = ["Rust Handyman", "Rust Handyman Services", "Marshall Rust", "Rust Home Repair", "A+ Plumbing & Drain",
           "Valley Wide Heating & Air", "Mr. Fixit Logan", "Quick Fix Maintenance", "Summit Electric",
           "Northern Utah Appliance Repair", "Bridgerland Pest Control", "True Level Flooring",
           "Cache Handyman Co.", "Precision Garage Doors", "All Seasons Roofing", "Allred Plumbing"]
PROPERTY_NAMES = ["Maple Court", "Aspen Village", "The Willows", "Canyon Terrace", "Riverside Flats",
                  "Center Street Townhomes", "Cedar Park", "Hillside Apartments", "University Commons",
                  "Old Main Lofts", "Sunset Duplexes", "Garden Grove", "Brookstone", "Parkview Plaza"]

STREET_NAMES = ["Main", "Center", "Oak", "Maple", "Elm", "Cedar", "Canyon", "Highland", "Park", "Lincoln",
                "Washington", "Lake", "Hill", "River", "Spring", "Aspen", "Birch", "Juniper", "Willow", "Sunset",
                "Meadow", "Valley View", "Cottonwood", "Mountain", "Ridge", "Church", "Mill", "Harvest",
                "Orchard", "Pioneer", "Golf Course", "Country Club", "Kingsley", "Sumac", "Hollow"]
SUFFIXES = ["St", "Street", "Ave", "Avenue", "Dr", "Drive", "Rd", "Road", "Ln", "Lane", "Way", "Ct", "Cir",
            "Blvd", "Pl", "Pkwy", "Loop", "Trl"]

# (city, state, state name, zip prefixes). Mostly Cache Valley and around it, plus enough
# other places that the model doesn't think every address is in Utah
CITIES = [("Logan", "UT", "Utah", ["84321", "84341"]), ("North Logan", "UT", "Utah", ["84341"]),
          ("Smithfield", "UT", "Utah", ["84335"]), ("Hyde Park", "UT", "Utah", ["84318"]),
          ("Providence", "UT", "Utah", ["84332"]), ("River Heights", "UT", "Utah", ["84321"]),
          ("Nibley", "UT", "Utah", ["84321"]), ("Hyrum", "UT", "Utah", ["84319"]),
          ("Wellsville", "UT", "Utah", ["84339"]), ("Millville", "UT", "Utah", ["84326"]),
          ("Richmond", "UT", "Utah", ["84333"]), ("Brigham City", "UT", "Utah", ["84302"]),
          ("Ogden", "UT", "Utah", ["84401", "84403", "84404"]), ("Layton", "UT", "Utah", ["84041"]),
          ("Salt Lake City", "UT", "Utah", ["84101", "84105", "84106", "84115"]), ("Provo", "UT", "Utah", ["84601", "84604"]),
          ("Orem", "UT", "Utah", ["84057"]), ("Preston", "ID", "Idaho", ["83263"]),
          ("Pocatello", "ID", "Idaho", ["83201", "83204"]), ("Idaho Falls", "ID", "Idaho", ["83401", "83402"]),
          ("Rexburg", "ID", "Idaho", ["83440"]), ("Boise", "ID", "Idaho", ["83702", "83706", "83709"]),
          ("Rock Springs", "WY", "Wyoming", ["82901"]), ("Denver", "CO", "Colorado", ["80205", "80219"]),
          ("Fort Collins", "CO", "Colorado", ["80521", "80525"]), ("Phoenix", "AZ", "Arizona", ["85008", "85016"]),
          ("Mesa", "AZ", "Arizona", ["85201", "85210"]), ("Las Vegas", "NV", "Nevada", ["89101", "89123"]),
          ("Reno", "NV", "Nevada", ["89502", "89509"]), ("Spokane", "WA", "Washington", ["99201", "99207"]),
          ("Portland", "OR", "Oregon", ["97206", "97214"]), ("Austin", "TX", "Texas", ["78704", "78745"]),
          ("Columbus", "OH", "Ohio", ["43201", "43215"]), ("Raleigh", "NC", "North Carolina", ["27603", "27609"]),
          ("Tampa", "FL", "Florida", ["33602", "33611"]), ("Kansas City", "MO", "Missouri", ["64111"]),
          ("Omaha", "NE", "Nebraska", ["68104"]), ("Albuquerque", "NM", "New Mexico", ["87106"])]
AREA_CODES = {"UT": ["435", "801", "385"], "ID": ["208", "986"], "WY": ["307"], "CO": ["303", "720", "970"],
              "AZ": ["480", "602"], "NV": ["702", "775"], "WA": ["509"], "OR": ["503", "971"], "TX": ["512", "737"],
              "OH": ["614"], "NC": ["919", "984"], "FL": ["813"], "MO": ["816"], "NE": ["402"], "NM": ["505"]}

ROOMS = ["kitchen", "master bathroom", "hall bathroom", "upstairs bathroom", "basement", "living room",
         "master bedroom", "back bedroom", "laundry room", "garage", "hallway", "dining room", "front entry"]

# What needs fixing. Each one is (category, text). {room} gets filled in
ISSUES = [
    ("Plumbing", "Kitchen sink is leaking under the cabinet and the bottom of the cabinet is soaked"),
    ("Plumbing", "Toilet in the {room} runs constantly and won't stop unless you jiggle the handle"),
    ("Plumbing", "Toilet is leaking at the base when flushed"),
    ("Plumbing", "Bathtub drain is clogged, water sits for hours"),
    ("Plumbing", "No hot water in the whole unit since this morning"),
    ("Plumbing", "Water heater is making a loud popping noise and there's water on the floor around it"),
    ("Plumbing", "Shower valve drips constantly even when turned all the way off"),
    ("Plumbing", "Garbage disposal is jammed and just hums"),
    ("Plumbing", "Low water pressure in the {room} faucet"),
    ("Plumbing", "Outside spigot on the north side is leaking"),
    ("Plumbing", "Sewer smell coming from the floor drain in the {room}"),
    ("Plumbing", "Washing machine drain backs up into the laundry sink"),
    ("Electrical", "Outlets on the {room} wall stopped working, breaker looks fine"),
    ("Electrical", "Light fixture in the {room} flickers and sometimes won't turn on"),
    ("Electrical", "GFCI outlet in the {room} keeps tripping"),
    ("Electrical", "Ceiling fan in the {room} wobbles and makes a grinding noise"),
    ("Electrical", "Breaker for the kitchen trips every time the microwave runs"),
    ("Electrical", "Doorbell doesn't work"),
    ("Electrical", "Bathroom exhaust fan is not working"),
    ("HVAC", "No heat. Furnace kicks on but only blows cold air"),
    ("HVAC", "AC is running but not cooling, unit is 84 degrees inside"),
    ("HVAC", "Thermostat screen is blank even with new batteries"),
    ("HVAC", "Furnace is making a loud banging noise when it starts"),
    ("HVAC", "Swamp cooler is leaking water onto the roof"),
    ("HVAC", "Furnace filter needs to be replaced and the vent covers are missing in the {room}"),
    ("Appliance", "Refrigerator is not cold, freezer still works"),
    ("Appliance", "Dishwasher won't drain and leaves standing water"),
    ("Appliance", "Oven doesn't heat up, stovetop burners work fine"),
    ("Appliance", "Dryer runs but doesn't get hot"),
    ("Appliance", "Microwave over the stove stopped working"),
    ("Appliance", "Ice maker is leaking water into the freezer"),
    ("Appliance", "Washer won't spin and clothes come out soaking wet"),
    ("Doors & Locks", "Front door deadbolt is hard to turn and sometimes won't lock"),
    ("Doors & Locks", "Sliding glass door is off its track and won't close all the way"),
    ("Doors & Locks", "Bedroom door won't latch"),
    ("Doors & Locks", "Garage door opener stopped working, door is stuck halfway"),
    ("Doors & Locks", "Storm door closer is broken and the door slams"),
    ("Doors & Locks", "Need the locks rekeyed for the new tenant"),
    ("Windows", "Window in the {room} won't stay open, the balance is broken"),
    ("Windows", "Cracked window pane in the {room}"),
    ("Windows", "Several window screens are torn or missing"),
    ("Windows", "Window blinds in the {room} are broken and need replacing"),
    ("Interior", "Hole in the drywall in the {room} about the size of a fist"),
    ("Interior", "Water stain on the {room} ceiling that keeps getting bigger"),
    ("Interior", "Carpet in the {room} is coming up at the seam"),
    ("Interior", "Kitchen cabinet door hinge is broken"),
    ("Interior", "Loose handrail on the stairs"),
    ("Interior", "Smoke detector in the {room} keeps chirping"),
    ("Interior", "Mold growing around the {room} window"),
    ("Interior", "Bathroom vanity drawer is broken and falls off the track"),
    ("Exterior", "Gutter is falling off the back of the house"),
    ("Exterior", "Roof is leaking into the {room} when it rains"),
    ("Exterior", "Fence panel blew down in the backyard"),
    ("Exterior", "Sprinkler line is broken in the front yard, water bubbling up near the sidewalk"),
    ("Exterior", "Sprinkler zone 3 won't turn on"),
    ("Exterior", "Front porch step is loose and wobbly"),
    ("Exterior", "Exterior light by the front door doesn't work"),
    ("Exterior", "Concrete walkway is heaved and is a trip hazard"),
    ("Pests", "Mice in the kitchen, droppings in the drawers"),
    ("Pests", "Ants coming in under the back door"),
    ("Pests", "Wasp nest under the eave above the front door"),
    ("Turnover", "Unit turn: patch and paint walls, replace blinds, deep clean carpets"),
    ("Turnover", "Move-out repairs: replace broken closet door, patch nail holes, replace two burnt out bulbs"),
]
# Extra detail that belongs with the description (it's about the problem, not orders for the vendor)
DETAILS = ["Started yesterday.", "It's been getting worse over the last week.", "Tenant already tried resetting it.",
           "Tenant tried plunging it with no luck.", "Happened after the storm last night.",
           "This is the second time this month.", "Tenant says it started after the power outage.",
           "There's a burning smell when it runs.", "Water is getting into the cabinet below.",
           "Tenant has a baby at home so this is a priority for them.", "It's making it hard to sleep.",
           "Tenant noticed it when they got home from work.", "Previous repair didn't hold."]
# Orders meant for the vendor. These never count as part of the description
VENDOR_NOTES = ["Please call the tenant before going over.", "Do not exceed $300 without approval.",
                "Take before and after photos and upload them with your invoice.",
                "Tenant has a dog, call first.", "Key is in the lockbox, code 4417.",
                "Please text the office when the job is done.", "Wear shoe covers inside the unit.",
                "Check in with the on-site manager first.", "Bill to the owner, not the tenant.",
                "Invoice must reference the work order number.", "Get approval for any parts over $150.",
                "Tenant works nights, schedule after 2 PM."]

# (what the model should answer, the ways a form might say it)
PRIORITIES = [("low", ["Low", "LOW", "Low Priority", "Low - when convenient"]),
              ("normal", ["Normal", "NORMAL", "Routine", "Standard", "Medium", "Regular", "Normal (3-5 days)"]),
              ("high", ["High", "HIGH", "High Priority", "High - 24-48 hrs"]),
              ("urgent", ["Urgent", "URGENT", "Emergency", "EMERGENCY", "Emergency - 24hr", "Urgent / Emergency"])]

STATUSES = ["Assigned", "New", "Open", "Scheduled", "Dispatched", "Pending vendor", "In Progress", "Waiting"]


class Fake:
    """Everything random goes through one Random, so the same seed always gives the same work order."""

    def __init__(self, seed):
        self.r = random.Random(seed)

    def pick(self, seq):
        return self.r.choice(seq)

    def chance(self, p):
        return self.r.random() < p

    def person(self):
        while True:
            first, last = self.pick(FIRST), self.pick(LAST)
            if f"{first} {last}" not in FIXTURE_PEOPLE:
                break
        style = self.r.random()
        if style < 0.62:
            return f"{first} {last}"
        if style < 0.72:
            return f"{first} {self.pick('ABCDEFGHJKLMNPRSTW')}. {last}"
        if style < 0.80:
            return f"{last}, {first}"
        if style < 0.86:
            return f"{first.upper()} {last.upper()}"
        if style < 0.91:
            return f"{first} & {self.pick(FIRST)} {last}"
        if style < 0.94:
            return f"{first} and {self.pick(FIRST)} {last}"
        return f"{first} {last}-{self.pick(LAST)}"

    def first_name(self):
        return self.pick(FIRST)

    def company(self):
        while True:
            name = f"{self.pick(COMPANY_HEAD)} {self.pick(COMPANY_TAIL)}"
            if not any(name.startswith(f) for f in FIXTURE_COMPANIES):
                return name

    def place(self):
        city, st, state_name, zips = self.pick(CITIES)
        z = self.pick(zips)
        if self.chance(0.1):
            z += f"-{self.r.randint(1000, 9999)}"
        return city, st, state_name, z

    def street(self, st):
        n = self.r.randint(1, 9999)
        if st == "UT" and self.chance(0.6):
            # Utah's grid addresses: 1550 N 400 E
            a, b = self.pick("NSEW"), self.pick("NSEW")
            while (a in "NS") == (b in "NS"):
                b = self.pick("NSEW")
            a = a if self.chance(0.85) else {"N": "North", "S": "South", "E": "East", "W": "West"}[a]
            b = b if self.chance(0.85) else {"N": "North", "S": "South", "E": "East", "W": "West"}[b]
            return f"{n} {a} {self.r.randint(1, 30) * 100 if self.chance(0.8) else self.r.randint(1, 3000)} {b}"
        pre = f"{self.pick(['N', 'S', 'E', 'W', 'North', 'West'])} " if self.chance(0.2) else ""
        return f"{n} {pre}{self.pick(STREET_NAMES)} {self.pick(SUFFIXES)}"

    def unit(self):
        """(the bare unit, how it reads written after a street)"""
        bare = self.pick([str(self.r.randint(1, 40)), f"{self.r.randint(1, 4)}{self.r.randint(0, 2)}{self.r.randint(1, 9)}",
                          f"{self.r.randint(1, 30)}{self.pick('ABCD')}", self.pick("ABCDEF"),
                          f"{self.pick('ABCD')}-{self.r.randint(1, 24)}", f"{self.r.randint(100, 450)}"])
        word = self.pick(["Unit", "Unit", "Apt", "Apt.", "#", "Suite", "Ste", "Space", "Bldg"])
        return bare, (f"#{bare}" if word == "#" else f"{word} {bare}")

    def phone(self, st):
        a = self.pick(AREA_CODES.get(st, ["435"]))
        b, c = self.r.randint(200, 989), self.r.randint(0, 9999)
        fmt = self.r.random()
        if fmt < 0.35:
            return f"({a}) {b}-{c:04d}"
        if fmt < 0.7:
            return f"{a}-{b}-{c:04d}"
        if fmt < 0.82:
            return f"{a}.{b}.{c:04d}"
        if fmt < 0.9:
            return f"{a} {b} {c:04d}"
        if fmt < 0.96:
            return f"+1 {a}-{b}-{c:04d}"
        return f"{a}{b}{c:04d}"

    def email(self, person=None):
        p = (person or f"{self.pick(FIRST)} {self.pick(LAST)}").replace(",", "").replace("&", "").split()
        user = self.pick([f"{p[0]}.{p[-1]}", f"{p[0][0]}{p[-1]}", f"{p[0]}{self.r.randint(1, 99)}"]).lower()
        return f"{user}@{self.pick(['gmail.com', 'yahoo.com', 'outlook.com', 'icloud.com', 'hotmail.com'])}"

    def domain(self, company):
        words = [w for w in company.lower().replace(",", "").replace(".", "").replace("&", "").split()
                 if w not in ("llc", "inc", "co")]
        return "".join(words[:2]) + self.pick([".com", ".com", "pm.com", ".net"])

    def date(self):
        y, m, d = self.pick([2025, 2026, 2026, 2027]), self.r.randint(1, 12), self.r.randint(1, 28)
        months = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
                  "October", "November", "December"]
        return self.pick([f"{m:02d}/{d:02d}/{y}", f"{m}/{d}/{y}", f"{m}/{d}/{y % 100:02d}", f"{y}-{m:02d}-{d:02d}",
                          f"{months[m - 1][:3]} {d}, {y}", f"{months[m - 1]} {d}, {y}"])

    def time(self):
        h, mnt = self.r.randint(7, 18), self.pick([0, 15, 30, 45, 5, 52])
        return f"{(h - 1) % 12 + 1}:{mnt:02d} {'AM' if h < 12 else 'PM'}"

    def wo_number(self):
        n = self.r.random()
        if n < 0.3:
            return str(self.r.randint(1000, 99999999))
        if n < 0.45:
            return f"WO-{self.r.randint(1000, 999999)}"
        if n < 0.55:
            return f"{self.r.randint(1000, 99999)}-{self.r.randint(1, 9)}"
        if n < 0.65:
            return f"{''.join(self.r.choice('ABCDEFGHJKMNPRSTW') for _ in range(2))}-{self.r.randint(100, 99999)}"
        if n < 0.73:
            return f"SR{self.r.randint(10000, 999999)}"
        if n < 0.81:
            return f"{self.pick([2025, 2026, 2027])}-{self.r.randint(1, 9999):04d}"
        if n < 0.88:
            return f"T-{self.r.randint(1000, 99999)}"
        if n < 0.94:
            return f"#{self.r.randint(100, 99999)}"
        return "".join(self.r.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(self.r.randint(6, 9)))

    def issue(self):
        cat, text = self.pick(ISSUES)
        text = text.replace("{room}", self.pick(ROOMS))
        if self.chance(0.15):
            text = text[0].lower() + text[1:]
        sentences = [text + "."]
        if self.chance(0.45):
            sentences.append(self.pick(DETAILS))
        if self.chance(0.12):
            sentences.append(self.pick(DETAILS))
        desc = " ".join(dict.fromkeys(sentences))
        style = self.r.random()
        if style < 0.12:      # AppFolio style "Kitchen (Sink) ..."
            desc = f"{self.pick(ROOMS).title()} ({cat}) {desc}"
        elif style < 0.22:
            desc = f"{self.pick(['Tenant reports', 'Resident reports', 'Resident says', 'Tenant called and said'])} {desc[0].lower()}{desc[1:]}"
        elif style < 0.27:
            desc = desc.upper()
        return cat, desc

    def priority(self):
        target, shown = self.pick(PRIORITIES)
        return target, self.pick(shown)


# The way a tenant writes about the problem in their own email or text: (short subject, what they say).
# Written with "the" rather than "my" so a property manager can relay them too ("Tenant says ...")
TENANT_ISSUES = [
    ("Water under the kitchen sink", "there's water pooling under the kitchen sink and the cabinet floor is getting soft"),
    ("No hot water", "we haven't had any hot water since yesterday morning"),
    ("Heater not working", "the heater runs but it's only blowing cold air"),
    ("Toilet keeps running", "the toilet in the hall bathroom won't stop running"),
    ("Garage door stuck", "the garage door opener hums but the door won't go up"),
    ("Dishwasher leaking", "the dishwasher leaks all over the floor every time we run it"),
    ("Smoke alarm chirping", "the smoke alarm in the hallway keeps chirping even after we changed the battery"),
    ("Fridge not cooling", "the fridge isn't keeping anything cold, the freezer side still works"),
    ("Cracked window", "one of the bedroom windows cracked and there's a draft coming through it"),
    ("Front door lock", "the front door lock is really hard to turn and sometimes won't lock at all"),
    ("Bathroom fan", "the bathroom fan makes a loud rattle whenever it's on"),
    ("Outlets not working", "the outlets on the kitchen counter stopped working"),
    ("Shower drain", "the shower drain backs up and the water takes forever to go down"),
    ("Ceiling stain", "there's a brown spot on the living room ceiling that keeps getting bigger"),
    ("Dryer", "the dryer runs but the clothes come out still wet"),
    ("Mice", "we keep finding mouse droppings in the kitchen drawers"),
    ("AC not cooling", "the AC is running but it's not cooling, it's 85 degrees in here"),
    ("Sprinkler", "one of the sprinkler heads in the front yard is broken and sprays the sidewalk"),
    ("Disposal", "the garbage disposal just hums and won't spin"),
    ("Oven", "the oven won't heat up but the burners on top work"),
    ("Washer", "the washer won't drain and there's standing water in it"),
    ("Sliding door", "the sliding glass door came off its track and won't close"),
    ("Stair railing", "the railing on the stairs is really loose"),
    ("Gutter", "the gutter on the back of the house is hanging off"),
    ("Flickering light", "the light in the master bedroom flickers and buzzes"),
    ("Water heater leak", "the water heater is leaking and there's water all over the utility room floor"),
    ("Toilet leak", "the toilet leaks at the base every time it's flushed"),
    ("Dripping faucet", "the bathtub faucet drips constantly, even turned all the way off"),
    ("Furnace noise", "the furnace makes a loud bang every time it kicks on"),
    ("Blinds", "the blinds in the living room are broken and won't close"),
    ("Doorbell", "the doorbell doesn't ring anymore"),
    ("Thermostat", "the thermostat screen went blank and the heat won't come on"),
    ("Clogged sink", "the bathroom sink is clogged and barely drains"),
    ("Leaky roof", "the roof is leaking into the back bedroom when it rains"),
    ("Fence", "a section of the backyard fence blew down in the wind"),
    ("Microwave", "the microwave over the stove stopped heating"),
]
TENANT_DETAILS = ["It started last night.", "I put a bowl under it for now.", "I already tried resetting the breaker.",
                  "It's been getting worse all week.", "I'm home most afternoons.", "We noticed it this morning.",
                  "It happened right after the storm.", "This is the second time this month.",
                  "I tried plunging it but it didn't help.", "There's a weird burning smell too."]

LONG_EXTRAS = ["The tenant also mentioned the {room} light switch is loose.", "While you're there, please check the smoke detectors.",
               "Also, the {room} door sticks and needs to be planed.", "Tenant says there's a musty smell in the {room}.",
               "Please also look at the caulking around the tub, it's peeling.", "The screen door closer is broken too.",
               "There's also a small leak under the {room} sink.", "Please replace any burnt out bulbs while you're there."]


def first_person(f):
    """(subject, what the tenant wrote about it)."""
    subject, text = f.pick(TENANT_ISSUES)
    extra = [f.pick(TENANT_DETAILS)] if f.chance(0.5) else []
    return subject, " ".join([text[0].upper() + text[1:] + "."] + extra)


def long_issue(f):
    """A longer description, a few sentences, like a property manager who writes it all out."""
    cat, desc = f.issue()
    more = [x.replace("{room}", f.pick(ROOMS)) for x in f.r.sample(LONG_EXTRAS, f.r.randint(1, 3))]
    more += f.r.sample(DETAILS, f.r.randint(0, 2))
    return cat, " ".join([desc] + more)
