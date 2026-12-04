"""Domain developer API source (developer.domain.com.au).

WHY AN API AND NOT SCRAPING
Australia's big property portals forbid scraping in their terms and run
aggressive bot protection. Domain offers an official developer API; on
sign-up you get the "Agents & Listings" package, which includes residential
listing search. Use that, within its quota and terms.

AUTH: OAuth 2.0 client credentials. Create a project in the developer portal,
add the Agents & Listings API, create an OAuth client, then:
    POST https://auth.domain.com.au/v1/connect/token
         grant_type=client_credentials&scope=api_listings_read   (HTTP Basic auth: client_id:client_secret)
-> {"access_token": "...", "expires_in": 43200, ...}   then send "Authorization: Bearer <token>".

SEARCH: POST https://api.domain.com.au/v1/listings/residential/_search
    {"listingType": "Sale", "propertyTypes": ["House"], "minBedrooms": 3,
     "locations": [{"state": "SA", "suburb": "Prospect", "postCode": "", "includeSurroundingSuburbs": false}],
     "pageSize": 100, "pageNumber": 1}
Results are capped at the first 1,000 per search, so search suburb by suburb.
Field names were checked against the portal docs on 2026-12-04; check the
current schema in the portal (minPrice/maxPrice/pageSize/pageNumber especially)
before relying on them.
"""

from __future__ import annotations

import os
import time
from typing import Any

import httpx

from ..models import Criteria, Listing
from ..price import parse_price

TOKEN_URL = "https://auth.domain.com.au/v1/connect/token"
SEARCH_URL = "https://api.domain.com.au/v1/listings/residential/_search"


def map_domain_listing(item: dict[str, Any]) -> Listing | None:
    if item.get("type") != "PropertyListing":
        return None  # "Project" entries are off-the-plan developments; skip for now
    lst = item.get("listing") or {}
    pd = lst.get("propertyDetails") or {}
    display = (lst.get("priceDetails") or {}).get("displayPrice", "")
    lo, hi = parse_price(display)
    slug = lst.get("listingSlug", "")
    return Listing(
        id=str(lst.get("id", "")),
        address=pd.get("displayableAddress", ""),
        suburb=str(pd.get("suburb", "")).title(),
        postcode=str(pd.get("postcode", "")),
        property_type=pd.get("propertyType", ""),
        price_display=display,
        price_min=lo,
        price_max=hi,
        bedrooms=pd.get("bedrooms"),
        bathrooms=pd.get("bathrooms"),
        carspaces=pd.get("carspaces"),
        land_area_m2=pd.get("landArea"),
        lat=pd.get("latitude"),
        lon=pd.get("longitude"),
        headline=lst.get("headline", ""),
        description=lst.get("summaryDescription", ""),
        url=f"https://www.domain.com.au/{slug}" if slug else "",
        source="domain",
    )


class DomainSource:
    name = "domain"

    def __init__(self, client_id: str | None = None, client_secret: str | None = None, *, client: httpx.Client | None = None, page_size: int = 100, max_pages: int = 3):
        self.client_id = client_id or os.environ.get("DOMAIN_CLIENT_ID", "")
        self.client_secret = client_secret or os.environ.get("DOMAIN_CLIENT_SECRET", "")
        if not (self.client_id and self.client_secret):
            raise RuntimeError("Set DOMAIN_CLIENT_ID and DOMAIN_CLIENT_SECRET (developer.domain.com.au), or use a CSV source.")
        self.http = client or httpx.Client(timeout=30)
        self.page_size = page_size
        self.max_pages = max_pages
        self._token: str | None = None
        self._expires = 0.0

    def token(self) -> str:
        if self._token and time.time() < self._expires - 60:  # refresh a minute early
            return self._token
        r = self.http.post(
            TOKEN_URL,
            data={"grant_type": "client_credentials", "scope": "api_listings_read"},
            auth=(self.client_id, self.client_secret),
        )
        r.raise_for_status()
        body = r.json()
        self._token, self._expires = body["access_token"], time.time() + float(body.get("expires_in", 3600))
        return self._token

    def fetch(self, criteria: Criteria) -> list[Listing]:
        suburbs = criteria.suburbs or [""]
        out: dict[str, Listing] = {}
        for suburb in suburbs:  # one search per suburb keeps each under the 1,000-result cap
            for page in range(1, self.max_pages + 1):
                body = {
                    "listingType": "Sale",
                    "propertyTypes": criteria.property_types,
                    "minBedrooms": criteria.min_bedrooms or None,
                    "minBathrooms": criteria.min_bathrooms or None,
                    "minCarspaces": criteria.min_carspaces or None,
                    "maxPrice": int(criteria.budget_max * (1 + criteria.stretch_pct / 100)),
                    "locations": [{"state": criteria.state, "suburb": suburb, "postCode": "", "includeSurroundingSuburbs": False}],
                    "pageSize": self.page_size,
                    "pageNumber": page,
                }
                body = {k: v for k, v in body.items() if v is not None}
                r = self.http.post(SEARCH_URL, json=body, headers={"Authorization": f"Bearer {self.token()}"})
                if r.status_code == 429:
                    raise RuntimeError("Domain API quota/rate limit reached; try later or reduce suburbs/pages.")
                r.raise_for_status()
                items = r.json()
                for item in items:
                    lst = map_domain_listing(item)
                    if lst:
                        out[lst.id] = lst  # de-duplicate across overlapping searches
                if len(items) < self.page_size:
                    break
        return list(out.values())
