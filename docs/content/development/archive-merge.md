# Live ordering

## Optional Live ordering

Live consumers can use `marketforge-ordering` independently of the historical executor. Direct consumption preserves caller order. Strict merging uses the same Shared selector as Lab and waits for a head or permanent exhaustion from every source. The bounded window can release messages during silence, report or reject late arrivals and distinguish inactivity from exhaustion.

The unit of delivery is a complete message. Ordering a frame by its timestamp does not order its individual rows across sources. Consumers retain each message's original information availability for causal reference selection. The component guide in `workshop/components/ordering/README.md` describes the resource bounds and release policies.
