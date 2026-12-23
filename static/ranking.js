// How stations are ranked: price age, distance and "best value".
// Plain functions with no page code, so they can be tested with `node --test`.
(function (root) {
    const OUTDATED_DAYS = 3;          // the same rule as OUTDATED_DAYS in places.py
    const DEFAULT_MPG = 25;
    const DEFAULT_TANK = 15;          // gallons
    const DAY_MS = 24 * 60 * 60 * 1000;

    // How old a price is now, in days. `fetchedAt` is when we got it.
    function ageDays(price, fetchedAt, now = Date.now()) {
        if (!price) return null;
        const updated = Date.parse(price.updated);
        if (!Number.isNaN(updated)) return Math.max(0, (now - updated) / DAY_MS);
        // Prices saved by the previous version only have a day count
        if (price.days_ago === null || price.days_ago === undefined) return null;
        return price.days_ago + Math.max(0, now - (fetchedAt || now)) / DAY_MS;
    }

    // A price with no known age can't be trusted to be current either
    const isOutdated = age => age === null || age > OUTDATED_DAYS;

    function ageText(age) {
        if (age === null) return 'Price age unknown';
        if (age < 1) return 'Updated today';
        if (age < 2) return 'Updated yesterday';
        return `Updated ${Math.floor(age)} days ago`;
    }

    // Straight-line miles between two {lat, lng} points
    function miles(a, b) {
        if (!a || !b || a.lat == null || b.lat == null) return null;
        const R = 3958.8, rad = x => x * Math.PI / 180;
        const dLat = rad(b.lat - a.lat), dLng = rad(b.lng - a.lng);
        const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLng / 2) ** 2;
        return 2 * R * Math.asin(Math.sqrt(h));
    }

    const CAR = {
        mpg: { label: 'Miles per gallon', min: 5, max: 150, fallback: DEFAULT_MPG },
        tank: { label: 'Tank size', min: 1, max: 60, fallback: DEFAULT_TANK },
    };
    // A number the user typed, or null when it is outside the allowed range
    function parseCar(kind, value) {
        const n = Number(value), { min, max } = CAR[kind];
        return Number.isFinite(n) && n >= min && n <= max ? n : null;
    }
    const carError = kind => `${CAR[kind].label} must be from ${CAR[kind].min} to ${CAR[kind].max}.`;
    const mpgOf = value => parseCar('mpg', value) ?? CAR.mpg.fallback;
    const tankOf = value => parseCar('tank', value) ?? CAR.tank.fallback;

    // Dollars to fill the tank here, plus the fuel burned driving there and back
    function tripCost(price, dist, mpg, tank) {
        if (dist === null || dist === undefined) return null;
        return price * (tankOf(tank) + 2 * dist / mpgOf(mpg));
    }

    // "Best value" is only fair when no station with unknown miles could turn out to be it.
    // Such a station costs at least a full tank at its price, however close it is.
    function canCompareValue(rows, tank) {
        const recent = rows.filter(r => r.price && !r.outdated);
        const candidates = recent.length ? recent : rows.filter(r => r.price);
        const known = candidates.filter(r => r.cost !== null);
        if (!known.length) return false;
        const best = Math.min(...known.map(r => r.cost));
        return candidates.every(r => r.cost !== null || r.price.price * tankOf(tank) >= best);
    }

    // Best first. Recent prices always beat outdated ones; stations with no price go last.
    function rank(stations, { fuel, sort = 'price', mpg, tank, fetchedAt, now = Date.now() }) {
        const rows = stations.map(station => {
            const price = station.prices && station.prices[fuel];
            const dist = station.dist === undefined ? null : station.dist;
            const age = ageDays(price, fetchedAt, now);
            return {
                station, price, dist, age,
                outdated: !!price && isOutdated(age),
                cost: price ? tripCost(price.price, dist, mpg, tank) : null,
            };
        });
        // When value can't be judged, sort by price and let the screen say so
        const byValue = sort === 'value' && canCompareValue(rows, tank);
        const group = r => !r.price ? 2 : r.outdated ? 1 : 0;
        const amount = r => !r.price ? 0 : byValue ? (r.cost ?? Infinity) : r.price.price;
        const far = r => r.dist ?? Infinity;
        const compare = (x, y) => (x === y ? 0 : x - y);
        rows.sort((a, b) => compare(group(a), group(b)) || compare(amount(a), amount(b)) || compare(far(a), far(b)));
        rows.byValue = byValue;    // whether the order really is by value
        rows.valueBlocked = sort === 'value' && !byValue && rows.some(r => r.price);
        return rows;
    }

    // What to call the first station. "Lowest listed" only if no listed price is lower.
    function headline(rows) {
        const top = rows[0];
        if (!top || !top.price) return '';
        if (!top.outdated) return rows.byValue ? 'Best value' : 'Cheapest';
        const lowest = rows.every(r => !r.price || r.price.price >= top.price.price);
        return lowest ? 'Lowest listed' : 'Best of the older prices';
    }

    const api = { OUTDATED_DAYS, DEFAULT_MPG, DEFAULT_TANK, ageDays, isOutdated, ageText, miles, mpgOf, tankOf, tripCost, rank, headline, parseCar, carError };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.Ranking = api;
})(this);
