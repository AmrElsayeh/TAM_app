from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from country_dictionary import COUNTRY_ALIASES

LOCAL_ASSISTANT_MODEL = "apichat-local-v1"


@dataclass(frozen=True)
class LocalAssistantResult:
    reply: str
    usage: dict[str, int]


def generate_local_assistant_reply(
    *,
    system_instruction: str,
    user_prompt: str,
    max_tokens: int,
    force_json: bool,
) -> LocalAssistantResult:
    mode = _detect_mode(system_instruction=system_instruction, user_prompt=user_prompt, force_json=force_json)
    if mode == "extract_profile":
        reply = _extract_profile_json(user_prompt)
    elif mode == "recommendations":
        reply = _recommendations_json(user_prompt)
    elif mode == "ack":
        reply = _ack_reply(user_prompt)
    elif mode == "guided":
        reply = _guided_reply(user_prompt)
    elif mode == "step_advice":
        reply = _step_advice_reply(user_prompt)
    else:
        reply = _free_chat_reply(user_prompt)

    # Approximate token counters for mobile budget tracking compatibility.
    prompt_tokens = max(1, len(system_instruction + user_prompt) // 4)
    completion_tokens = max(1, len(reply) // 4)
    total_tokens = prompt_tokens + completion_tokens
    usage = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
    }
    # Keep output compact when caller asks for low output budget.
    if max_tokens > 0 and completion_tokens > max_tokens:
        reply = reply[: max(80, max_tokens * 4)].strip()
        usage["completion_tokens"] = max(1, len(reply) // 4)
        usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
    return LocalAssistantResult(reply=reply, usage=usage)


def _detect_mode(*, system_instruction: str, user_prompt: str, force_json: bool) -> str:
    lower_prompt = user_prompt.lower()
    lower_system = system_instruction.lower()
    if "extract structured travel fields from the answer" in lower_prompt:
        return "extract_profile"
    if (
        "generate travel recommendations based on this profile" in lower_prompt
        and "return strict json only in this format" in lower_prompt
    ):
        return "recommendations"
    if "short professional acknowledgment" in lower_prompt:
        return "ack"
    if "write one natural assistant reply" in lower_prompt:
        return "guided"
    if "practical travel advice for this step only" in lower_prompt:
        return "step_advice"
    if force_json:
        return "extract_profile"
    if "travel ai assistant" in lower_system or "real assistant" in lower_prompt:
        return "free_chat"
    return "free_chat"


def _has_arabic(text: str) -> bool:
    return bool(re.search(r"[\u0600-\u06FF]", text))


def _extract_quoted_value(label: str, text: str) -> str:
    pattern = rf"{re.escape(label)}\s*:\s*\"([^\"]*)\""
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if not match:
        return ""
    return match.group(1).strip()


def _ack_reply(user_prompt: str) -> str:
    answer = _extract_quoted_value("User answer", user_prompt)
    if _has_arabic(answer):
        return "تم تسجيل الإجابة بنجاح."
    return "Perfect, your answer has been captured."


def _guided_reply(user_prompt: str) -> str:
    lower = user_prompt.lower()
    is_final = "final mandatory question" in lower
    user_answer = _extract_quoted_value("User answer", user_prompt)
    next_question = _extract_quoted_value("Next required question", user_prompt)
    is_ar = _has_arabic(user_answer) or _has_arabic(next_question) or _has_arabic(user_prompt)
    if is_final:
        return (
            "ممتاز، تم جمع كل البيانات المطلوبة للرحلة. اضغط Next لبدء التحليل."
            if is_ar
            else "Great, all required trip details are captured. Press Next to start analysis."
        )
    if not next_question:
        return "تابع بالاختيار التالي." if is_ar else "Please continue with the next selection."
    if is_ar:
        return f"تم تسجيل إجابتك. السؤال التالي: {next_question}"
    return f"Noted. Next question: {next_question}"


def _step_advice_reply(user_prompt: str) -> str:
    step_question = _extract_quoted_value("Current step question", user_prompt)
    user_question = _extract_quoted_value("User asks", user_prompt)
    combined = f"{step_question}\n{user_question}".strip()
    is_ar = _has_arabic(combined)
    lower = combined.lower()
    if "london" in lower or "لندن" in combined:
        if is_ar:
            return (
                "لندن مناسبة جدًا للعائلة: London Eye، متحف العلوم، Hyde Park، وTower Bridge. "
                "اختر الأنشطة المناسبة للعمر ثم أكمل الإجابة."
            )
        return (
            "London is family-friendly: London Eye, Science Museum, Hyde Park, and Tower Bridge. "
            "Pick age-appropriate activities, then continue."
        )
    if is_ar:
        return "اختر الخيارات الأقرب لاهتمامات الرحلة والميزانية، ثم أكمل للسؤال التالي."
    return "Choose options that best match your trip purpose and budget, then continue."


def _free_chat_reply(user_prompt: str) -> str:
    question = _extract_quoted_value("User question", user_prompt)
    if not question:
        question = user_prompt.strip()
    is_ar = _has_arabic(question)
    lower_q = question.lower()
    destination = _extract_destination_country(user_prompt)
    if (
        "create my trip" in lower_q
        or "create the trip" in lower_q
        or "build my trip" in lower_q
        or "plan my trip" in lower_q
        or "انشئ رحلتي" in question
        or "انشاء رحله" in question
        or "انشئ رحلة" in question
        or "انشيء رحلتي" in question
    ):
        profile = _extract_profile_payload(user_prompt)
        return _build_trip_plan_reply(profile=profile, is_ar=is_ar)
    if "london" in lower_q or "لندن" in question:
        if is_ar:
            return (
                "نعم، لندن ممتازة للعائلة. أبرز الخيارات: London Eye، متحف العلوم، Hyde Park، "
                "والقوارب في نهر التايمز. إذا تريد، أرتب لك برنامج يومي حسب الأعمار."
            )
        return (
            "Yes, London is great for families: London Eye, Science Museum, Hyde Park, "
            "and Thames boat rides. I can draft a day-by-day plan by age group."
        )
    if destination:
        if is_ar:
            return (
                f"أكيد. بخصوص {destination} أقدر أوصي بأماكن مناسبة حسب نوع الرحلة (عائلية/دينية/ترفيهية) "
                "ثم نختار الأنسب مع الميزانية."
            )
        return (
            f"Sure. For {destination}, I can suggest options based on trip style "
            "(family, religious, leisure) and budget."
        )
    if is_ar:
        return "أكيد. اكتب تفضيلك (دولة/ميزانية/نوع الأنشطة) وسأقترح خيارات عملية مباشرة."
    return "Sure. Share destination, budget, and activity style, and I will suggest practical options."


def _extract_profile_json(user_prompt: str) -> str:
    answer = _extract_quoted_value("Answer", user_prompt)
    current_country = _extract_country_from_labeled(answer, "current country") or _extract_country(answer)
    destination_country = _extract_country_from_labeled(answer, "destination country") or _extract_country(answer)
    destination_city = _extract_field(answer, "destination city")
    travelers = _extract_int_from_labeled(answer, "travelers") or _extract_first_int(answer)
    duration = _extract_int_from_labeled(answer, "duration") or _extract_duration(answer)
    start_date = _extract_iso_date(answer)

    currently_inside_saudi = None
    trip_inside_saudi = None
    trip_inside_current = None

    if current_country:
        currently_inside_saudi = current_country == "Saudi Arabia"
    if destination_country:
        trip_inside_saudi = destination_country == "Saudi Arabia"
    if current_country and destination_country:
        trip_inside_current = current_country == destination_country

    payload: dict[str, Any] = {
        "currentCountry": current_country,
        "destinationCountry": destination_country,
        "destinationCity": destination_city,
        "currentlyInsideSaudi": currently_inside_saudi,
        "tripInsideSaudi": trip_inside_saudi,
        "tripInsideCurrentCountry": trip_inside_current,
        "familyMembers": travelers,
        "foodPreference": answer if "food" in answer.lower() or "مطعم" in answer else None,
        "hotelPreference": answer if "hotel" in answer.lower() or "فندق" in answer else None,
        "transportationPreference": answer if "transport" in answer.lower() or "تنقل" in answer else None,
        "religiousPreference": answer if "relig" in answer.lower() or "ديني" in answer else None,
        "activitiesPreference": answer if "activit" in answer.lower() or "نشاط" in answer else None,
        "budgetPreference": answer if "budget" in answer.lower() or "ميزاني" in answer else None,
        "tripDurationDays": duration,
        "tripStartDate": start_date,
    }
    return json.dumps(payload, ensure_ascii=False)


def _recommendations_json(user_prompt: str) -> str:
    country = _extract_quoted_value("Destination country", user_prompt) or "Destination"
    city = _extract_quoted_value("Destination city (if available)", user_prompt) or country
    normalized_country = _normalize_country(country) or country

    dataset = _country_dataset(normalized_country, city)
    return json.dumps(dataset, ensure_ascii=False)


def _country_dataset(country: str, city: str) -> dict[str, list[dict[str, str]]]:
    # Minimal curated real-world names for core requested destinations.
    if country == "United Kingdom":
        return {
            "flights": _items([
                ("British Airways", "LHR route", "Round-trip option"),
                ("Saudia", "RUH → LHR", "Direct route option"),
                ("Virgin Atlantic", "LHR route", "Evening departure"),
                ("Qatar Airways", "Via Doha", "Flexible return"),
                ("Emirates", "Via Dubai", "Premium economy option"),
            ]),
            "hotels": _items([
                ("The Savoy", "London", "Luxury riverside stay"),
                ("The Ritz London", "London", "Classic heritage hotel"),
                ("Claridge's", "Mayfair, London", "Art deco style stay"),
                ("Shangri-La The Shard", "London", "Skyline city views"),
                ("The Langham", "London", "Family-friendly luxury"),
            ]),
            "restaurants": _items([
                ("Dishoom Covent Garden", "London", "Indian-inspired menu"),
                ("Gymkhana", "London", "Fine dining Indian"),
                ("The Ledbury", "London", "Award-winning tasting"),
                ("Rules", "London", "Historic British cuisine"),
                ("Sketch", "London", "Creative dining experience"),
            ]),
            "touristAttractions": _items([
                ("London Eye", "London", "City panorama wheel"),
                ("Tower Bridge", "London", "Iconic river landmark"),
                ("British Museum", "London", "World history collections"),
                ("Buckingham Palace", "London", "Royal landmark visit"),
                ("Tower of London", "London", "Historic fortress site"),
            ]),
            "religiousSites": _items([
                ("St. Paul's Cathedral", "London", "Historic cathedral visit"),
                ("Westminster Abbey", "London", "Gothic heritage site"),
                ("Baitul Futuh Mosque", "London", "Major mosque complex"),
                ("East London Mosque", "London", "Community mosque"),
                ("Hope Street Church", "Liverpool", "Historic church"),
            ]),
            "toursAndActivities": _items([
                ("Hop-on Hop-off Bus Tour", "London", "Flexible city tour"),
                ("City Walking Tour", "London", "Guided old-city route"),
                ("Thames River Cruise", "London", "Scenic water activity"),
                ("Warner Bros Studio Tour", "London", "Family entertainment"),
                ("Stonehenge Day Tour", "Salisbury", "Full-day excursion"),
            ]),
            "transportation": _items([
                ("Oyster Card Metro", "London", "Low-cost urban transport"),
                ("Black Cab", "London", "Door-to-door transport"),
                ("National Rail Pass", "UK", "Intercity rail option"),
                ("Airport Express", "London", "Fast airport transfer"),
                ("Private Chauffeur", "London", "Premium transfer"),
            ]),
            "shopping": _items([
                ("Oxford Street", "London", "Major retail avenue"),
                ("Westfield London", "London", "Large indoor mall"),
                ("Harrods", "Knightsbridge", "Luxury department store"),
                ("Covent Garden", "London", "Boutiques and crafts"),
                ("Bicester Village", "Oxfordshire", "Designer outlet"),
            ]),
            "entertainment": _items([
                ("West End Show", "London", "Live theatre performance"),
                ("O2 Arena Event", "London", "Concert and events"),
                ("Hyde Park Summer Fest", "London", "Seasonal event"),
                ("SEA LIFE Aquarium", "London", "Family attraction"),
                ("Madame Tussauds", "London", "Interactive museum"),
            ]),
            "localExperiences": _items([
                ("Afternoon Tea", "London", "Classic British ritual"),
                ("Borough Market Walk", "London", "Street food tasting"),
                ("Camden Market Tour", "London", "Local culture market"),
                ("Notting Hill Stroll", "London", "Neighborhood exploration"),
                ("Football Match Day", "London", "Local sports atmosphere"),
            ]),
        }

    base_city = city if city and city.strip() else country
    return {
        "flights": _items([
            (f"{country} Air Option 1", country, "Round-trip option"),
            (f"{country} Air Option 2", country, "Direct route"),
            (f"{country} Air Option 3", country, "Evening departure"),
            (f"{country} Air Option 4", country, "Flexible return"),
            (f"{country} Air Option 5", country, "Premium cabin"),
        ]),
        "hotels": _items([
            (f"{base_city} Grand Hotel", base_city, "Central location"),
            (f"{base_city} Palace Hotel", base_city, "Family-friendly stay"),
            (f"{base_city} Royal Suites", base_city, "Spacious rooms"),
            (f"{base_city} Skyline Hotel", base_city, "City view rooms"),
            (f"{base_city} Heritage Inn", base_city, "Cultural district"),
        ]),
        "restaurants": _items([
            (f"{base_city} Market Kitchen", base_city, "Local cuisine"),
            (f"{base_city} Family Grill", base_city, "Casual dining"),
            (f"{base_city} Spice House", base_city, "Flavor-rich menu"),
            (f"{base_city} Sea Table", base_city, "Seafood specialties"),
            (f"{base_city} Artisan Cafe", base_city, "Light meals"),
        ]),
        "touristAttractions": _items([
            (f"{base_city} Old Town", base_city, "Historic district"),
            (f"{base_city} Panorama Tower", base_city, "City views"),
            (f"{base_city} National Museum", base_city, "Cultural exhibits"),
            (f"{base_city} River Walk", base_city, "Scenic route"),
            (f"{base_city} Central Square", base_city, "Popular landmark"),
        ]),
        "religiousSites": _items([
            (f"{base_city} Grand Mosque", base_city, "Religious landmark"),
            (f"{base_city} Historic Church", base_city, "Heritage worship site"),
            (f"{base_city} Cathedral", base_city, "Architectural site"),
            (f"{base_city} Islamic Center", base_city, "Community prayer site"),
            (f"{base_city} Shrine", base_city, "Spiritual visit"),
        ]),
        "toursAndActivities": _items([
            (f"{base_city} Walking Tour", base_city, "Guided city walk"),
            (f"{base_city} Day Excursion", base_city, "Half-day trip"),
            (f"{base_city} Cultural Workshop", base_city, "Hands-on activity"),
            (f"{base_city} River Cruise", base_city, "Leisure activity"),
            (f"{base_city} Local Food Tour", base_city, "Taste experience"),
        ]),
        "transportation": _items([
            ("Metro Pass", base_city, "Budget-friendly transport"),
            ("Taxi Service", base_city, "Flexible transport"),
            ("Rail Pass", country, "Intercity movement"),
            ("Airport Shuttle", base_city, "Reliable transfer"),
            ("Private Driver", base_city, "Premium mobility"),
        ]),
        "shopping": _items([
            (f"{base_city} Central Mall", base_city, "Main shopping center"),
            (f"{base_city} Souk", base_city, "Traditional market"),
            (f"{base_city} Outlet", base_city, "Discount shopping"),
            (f"{base_city} Luxury Avenue", base_city, "Premium brands"),
            (f"{base_city} Artisan Market", base_city, "Local products"),
        ]),
        "entertainment": _items([
            (f"{base_city} Live Show", base_city, "Evening entertainment"),
            (f"{base_city} Theme Park", base_city, "Family entertainment"),
            (f"{base_city} Concert Arena", base_city, "Music events"),
            (f"{base_city} Cinema Complex", base_city, "Movie experience"),
            (f"{base_city} Festival Zone", base_city, "Seasonal events"),
        ]),
        "localExperiences": _items([
            (f"{base_city} Local Market Tour", base_city, "Authentic culture"),
            (f"{base_city} Street Food Walk", base_city, "Taste local flavors"),
            (f"{base_city} Heritage Quarter Visit", base_city, "Local history"),
            (f"{base_city} Crafts Workshop", base_city, "Traditional crafts"),
            (f"{base_city} Neighborhood Stroll", base_city, "Community vibe"),
        ]),
    }


def _items(values: list[tuple[str, str, str]]) -> list[dict[str, str]]:
    return [{"name": name, "location": location, "details": details} for name, location, details in values]


def _extract_destination_country(text: str) -> str:
    candidate = _extract_quoted_value("destinationCountry", text)
    if candidate:
        return candidate
    return _extract_country(text) or ""


def _extract_profile_payload(text: str) -> dict[str, Any]:
    for marker in ("Current travel profile JSON:", "Current profile JSON:"):
        idx = text.find(marker)
        if idx == -1:
            continue
        start = text.find("{", idx)
        if start == -1:
            continue
        try:
            obj, _ = json.JSONDecoder().raw_decode(text[start:])
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return {}


def _build_trip_plan_reply(*, profile: dict[str, Any], is_ar: bool) -> str:
    destination_city = _to_clean_text(profile.get("destinationCity")) or "Riyadh"
    destination_country = _to_clean_text(profile.get("destinationCountry")) or "Saudi Arabia"
    start_date = _to_clean_text(profile.get("tripStartDate")) or "TBD"
    family_members = _to_int(profile.get("familyMembers")) or 1
    duration_days = _to_int(profile.get("tripDurationDays")) or 5
    budget = _to_clean_text(profile.get("budgetPreference")) or ("متوسطة" if is_ar else "Mid-range")
    hotel_pref = _to_clean_text(profile.get("hotelPreference")) or ("4 نجوم" if is_ar else "4-star")
    food_pref = _to_clean_text(profile.get("foodPreference")) or ("محلي + عالمي" if is_ar else "Local + International")
    transport = _to_clean_text(profile.get("transportationPreference")) or ("Taxi + Metro")
    activities = _to_clean_text(profile.get("activitiesPreference")) or ("Mixed activities" if not is_ar else "أنشطة متنوعة")
    religious = _to_clean_text(profile.get("religiousPreference")) or ("Balanced")

    if is_ar:
        return (
            "تم إنشاء خطة الرحلة بناءً على إجاباتك:\n"
            f"- الوجهة: {destination_city}, {destination_country}\n"
            f"- تاريخ الرحلة: {start_date} لمدة {duration_days} أيام\n"
            f"- عدد المسافرين: {family_members}\n"
            f"- الميزانية: {budget}\n"
            f"- الفندق المفضل: {hotel_pref}\n"
            f"- تفضيل الطعام: {food_pref}\n"
            f"- التنقل: {transport}\n"
            f"- الأنشطة: {activities}\n"
            f"- التفضيل الديني: {religious}\n"
            "إذا مناسب، اضغط Analyze للانتقال إلى خيارات الحجز."
        )

    return (
        "Trip created based on your answers:\n"
        f"- Destination: {destination_city}, {destination_country}\n"
        f"- Trip date: {start_date} for {duration_days} days\n"
        f"- Travelers: {family_members}\n"
        f"- Budget: {budget}\n"
        f"- Hotel style: {hotel_pref}\n"
        f"- Food preference: {food_pref}\n"
        f"- Transport: {transport}\n"
        f"- Activities: {activities}\n"
        f"- Religious interest: {religious}\n"
        "If this looks good, press Analyze to continue booking."
    )


def _to_clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return text


def _to_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        value = value.strip()
        if value.isdigit():
            return int(value)
    return None


def _extract_country_from_labeled(text: str, label: str) -> str | None:
    field = _extract_field(text, label)
    if not field:
        return None
    return _normalize_country(field)


def _extract_field(text: str, label: str) -> str | None:
    pattern = rf"{re.escape(label)}\s*:\s*([^\n|]+)"
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if not match:
        return None
    value = match.group(1).strip()
    return value or None


def _extract_int_from_labeled(text: str, label: str) -> int | None:
    value = _extract_field(text, label)
    if not value:
        return None
    match = re.search(r"(\d+)", value)
    if not match:
        return None
    return int(match.group(1))


def _extract_first_int(text: str) -> int | None:
    match = re.search(r"\b(\d{1,2})\b", text)
    if not match:
        return None
    return int(match.group(1))


def _extract_duration(text: str) -> int | None:
    match = re.search(r"(\d+)\s*(day|days|يوم|أيام|ايام)", text, flags=re.IGNORECASE)
    if not match:
        return None
    return int(match.group(1))


def _extract_iso_date(text: str) -> str | None:
    match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
    if match:
        return match.group(1)
    return None


def _normalize_country(text: str) -> str | None:
    lowered = text.strip().lower()
    if not lowered:
        return None
    for canonical, aliases in COUNTRY_ALIASES.items():
        if canonical.lower() == lowered:
            return canonical
        for alias in aliases:
            if alias.strip().lower() == lowered:
                return canonical
    for canonical, aliases in COUNTRY_ALIASES.items():
        if canonical.lower() in lowered:
            return canonical
        for alias in aliases:
            alias_l = alias.strip().lower()
            if alias_l and alias_l in lowered:
                return canonical
    return None


def _extract_country(text: str) -> str | None:
    lowered = text.lower()
    for canonical, aliases in COUNTRY_ALIASES.items():
        if canonical.lower() in lowered:
            return canonical
        for alias in aliases:
            alias_l = alias.lower()
            if alias_l and alias_l in lowered:
                return canonical
    return None
