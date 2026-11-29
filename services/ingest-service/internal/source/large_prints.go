package source

import (
	"sort"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
)

// maxLargePrintsPerTick bounds how many prints one tick carries. The largest
// prints are kept, so a burst still surfaces the observations that matter
// instead of growing the Kafka record without limit.
const maxLargePrintsPerTick = 20

// printCollector keeps the trades of one observation that are large enough to
// mark on a chart. A threshold of zero disables collection.
type printCollector struct {
	minNotional float64
	prints      []domain.LargePrint
}

func newPrintCollector(minNotional float64) printCollector {
	return printCollector{minNotional: minNotional}
}

// add records one trade when its notional (price times size, in the quote
// currency) reaches the threshold. Unusable values are ignored, matching the
// tick's own validation.
func (c *printCollector) add(price, size float64, buy bool, tsMillis int64) {
	if c.minNotional <= 0 || price <= 0 || size < 0 || tsMillis <= 0 {
		return
	}
	notional := price * size
	if notional < c.minNotional {
		return
	}
	c.prints = append(c.prints, domain.LargePrint{
		TsMillis: tsMillis,
		Price:    price,
		Size:     size,
		Buy:      buy,
		Notional: notional,
	})
}

// result returns the collected prints, trimmed to the largest
// maxLargePrintsPerTick by notional and ordered by trade time so a chart draws
// them chronologically.
func (c *printCollector) result() []domain.LargePrint {
	if len(c.prints) == 0 {
		return nil
	}
	prints := c.prints
	if len(prints) > maxLargePrintsPerTick {
		sort.SliceStable(prints, func(i, j int) bool {
			return prints[i].Notional > prints[j].Notional
		})
		prints = prints[:maxLargePrintsPerTick]
	}
	sort.SliceStable(prints, func(i, j int) bool {
		if prints[i].TsMillis != prints[j].TsMillis {
			return prints[i].TsMillis < prints[j].TsMillis
		}
		return prints[i].Notional < prints[j].Notional
	})
	return prints
}
