const test = require('node:test');
const assert = require('node:assert');
const R = require('../static/ranking.js');

const NOW = Date.parse('2026-12-23T12:00:00Z');
const hoursOld = h => new Date(NOW - h * 3600000).toISOString();
const station = (id, price, hours, dist) =>
    ({ id, dist, prices: price === null ? {} : { Regular: { price, updated: hoursOld(hours) } } });
const order = (stations, options = {}) =>
    R.rank(stations, { fuel: 'Regular', now: NOW, ...options }).map(r => r.station.id);

test('over 3 days old is outdated', () => {
    assert.strictEqual(R.isOutdated(R.ageDays({ updated: hoursOld(71) }, NOW, NOW)), false);
    assert.strictEqual(R.isOutdated(R.ageDays({ updated: hoursOld(73) }, NOW, NOW)), true);
    assert.strictEqual(R.isOutdated(R.ageDays({ days_ago: null }, NOW, NOW)), true);
});

test('saved results keep ageing', () => {
    const fiveDaysLater = NOW + 5 * 86400000;
    assert.strictEqual(R.ageDays({ updated: hoursOld(24) }, NOW, fiveDaysLater), 6);
    assert.strictEqual(R.ageDays({ days_ago: 1 }, NOW, fiveDaysLater), 6);
});

test('an old price does not win cheapest', () => {
    const list = [station('old', 2.79, 288, 0.4), station('fresh', 3.05, 2, 3), station('none', null, 0, 0.1)];
    assert.deepStrictEqual(order(list), ['fresh', 'old', 'none']);
});

test('best value counts the drive there and back', () => {
    const list = [station('near', 3.15, 1, 0.5), station('far', 3.05, 1, 8)];
    assert.deepStrictEqual(order(list), ['far', 'near']);
    assert.deepStrictEqual(order(list, { sort: 'value' }), ['near', 'far']);
    // 15 gal + 2 * 8 mi / 25 mpg, at $3.05
    assert.strictEqual(R.tripCost(3.05, 8, 25, 15).toFixed(2), '47.70');
});

test('MPG and tank size change the answer', () => {
    const list = [station('near', 3.15, 1, 0.5), station('far', 3.05, 1, 8)];
    assert.deepStrictEqual(order(list, { sort: 'value', mpg: 25, tank: 15 }), ['near', 'far']);
    assert.deepStrictEqual(order(list, { sort: 'value', mpg: 60, tank: 30 }), ['far', 'near']);
});

test('nonsense car settings fall back to 25 MPG and 15 gallons', () => {
    for (const bad of [undefined, '', 'abc', 0, -5, 9999]) {
        assert.strictEqual(R.mpgOf(bad), 25);
        assert.strictEqual(R.tankOf(bad), 15);
    }
    assert.strictEqual(R.mpgOf('32'), 32);
});

test('works when distances are unknown', () => {
    const list = [station('b', 3.2, 1), station('a', 3.1, 1)];
    assert.strictEqual(R.miles(null, { lat: 1, lng: 1 }), null);
    assert.deepStrictEqual(order(list), ['a', 'b']);
    assert.strictEqual(order(list, { sort: 'value' }).length, 2);
});

test('age wording', () => {
    assert.strictEqual(R.ageText(0.5), 'Updated today');
    assert.strictEqual(R.ageText(1.5), 'Updated yesterday');
    assert.strictEqual(R.ageText(12.3), 'Updated 12 days ago');
    assert.strictEqual(R.ageText(null), 'Price age unknown');
});

const ranked = stations => R.rank(stations, { fuel: 'Regular', now: NOW, sort: 'value' });

test('no miles at all: no best value, sorted by price instead', () => {
    const rows = ranked([station('dear', 3.29, 1), station('cheap', 3.05, 1)]);
    assert.strictEqual(rows.byValue, false);
    assert.strictEqual(rows.valueBlocked, true);
    assert.strictEqual(rows[0].station.id, 'cheap');
});

test('a much cheaper station with no miles is not beaten by one that has them', () => {
    const rows = ranked([station('dear', 3.9, 1, 0.5), station('cheap', 2.0, 1)]);
    assert.strictEqual(rows.byValue, false);
    assert.strictEqual(rows[0].station.id, 'cheap');
});

test('a missing station that could not win anyway does not block best value', () => {
    const rows = ranked([station('near', 3.1, 1, 0.5), station('nowhere', 3.9, 1)]);
    assert.strictEqual(rows.byValue, true);
    assert.strictEqual(rows.valueBlocked, false);
    assert.strictEqual(rows[0].station.id, 'near');
});

test('"Lowest listed" is only used for the lowest price', () => {
    const list = [station('far', 2.9, 200, 20), station('near', 3.0, 200, 0.2)];
    const byValue = ranked(list);
    assert.strictEqual(byValue[0].station.id, 'near');
    assert.strictEqual(R.headline(byValue), 'Best of the older prices');
    const byPrice = R.rank(list, { fuel: 'Regular', now: NOW });
    assert.strictEqual(R.headline(byPrice), 'Lowest listed');
});

test('headline for recent prices', () => {
    const list = [station('a', 3.0, 1, 1)];
    assert.strictEqual(R.headline(ranked(list)), 'Best value');
    assert.strictEqual(R.headline(R.rank(list, { fuel: 'Regular', now: NOW })), 'Cheapest');
});

test('out-of-range car settings are refused, with the range in the message', () => {
    for (const bad of ['', 'abc', '4', '151']) assert.strictEqual(R.parseCar('mpg', bad), null);
    for (const bad of ['0', '61']) assert.strictEqual(R.parseCar('tank', bad), null);
    assert.strictEqual(R.parseCar('mpg', '150'), 150);
    assert.strictEqual(R.parseCar('tank', '1'), 1);
    assert.strictEqual(R.carError('mpg'), 'Miles per gallon must be from 5 to 150.');
    assert.strictEqual(R.carError('tank'), 'Tank size must be from 1 to 60.');
});
