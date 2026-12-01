package source

import (
	"encoding/json"
	"testing"
)

// Binance sends both "m" (buyer is maker) and "M" (ignore, true for
// aggTrades). Go's JSON decoder matches field names case-insensitively, so a
// payload whose only bool field was tagged "m" had BuyerIsMaker overwritten by
// "M" and every trade looked like a taker sell. These tests pin the decoder
// behaviour and the resulting taker split.
func TestBinanceAggTradeKeepsBuyerIsMakerSeparateFromIgnore(t *testing.T) {
	payload := []byte(`{"a":1,"p":"100","q":"2","T":1000,"m":false,"M":true}`)

	var trade binanceAggTrade
	if err := json.Unmarshal(payload, &trade); err != nil {
		t.Fatalf("decode: %v", err)
	}
	if trade.BuyerIsMaker {
		t.Fatal("the M ignore flag must not overwrite m (buyer is maker)")
	}
	if !trade.Ignore {
		t.Fatal("expected the M flag to be captured on its own field")
	}

	tick, ok := aggregateBinanceTrades("BTCUSDT", []binanceAggTrade{trade}, 0)
	if !ok {
		t.Fatal("expected a tick")
	}
	if tick.BuyVolume != 2 {
		t.Fatalf("a buyer-is-taker trade must count as taker buy, got %v", tick.BuyVolume)
	}
}

func TestBinanceAggTradeTakerSell(t *testing.T) {
	payload := []byte(`{"a":2,"p":"100","q":"3","T":2000,"m":true,"M":true}`)

	var trade binanceAggTrade
	if err := json.Unmarshal(payload, &trade); err != nil {
		t.Fatalf("decode: %v", err)
	}
	tick, ok := aggregateBinanceTrades("BTCUSDT", []binanceAggTrade{trade}, 0)
	if !ok {
		t.Fatal("expected a tick")
	}
	if tick.BuyVolume != 0 || tick.Volume != 3 {
		t.Fatalf("a buyer-is-maker trade must be taker sell, got %+v", tick)
	}
}

func TestBinanceStreamTradeKeepsMakerSeparateFromIgnore(t *testing.T) {
	payload := []byte(`{"e":"aggTrade","s":"BTCUSDT","a":7,"p":"100","q":"1.5","T":3000,"m":false,"M":true}`)

	trade, ok, err := parseBinanceStreamTrade(payload)
	if err != nil || !ok {
		t.Fatalf("parse: ok=%v err=%v", ok, err)
	}
	if !trade.Buy {
		t.Fatal("a buyer-is-taker stream trade must be a taker buy")
	}
}
