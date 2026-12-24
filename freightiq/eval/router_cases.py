"""Held-out router test set: phrasings that do not appear in the intent model's templates.

Each case: question, expected tool, the arguments that must match. Follow-up cases carry the
previous turn's context. Used to compare the keyword router with the ML router.
"""
from __future__ import annotations

CASES = [
    # network status
    ("how're things looking across the network?", "network_kpis", {}),
    ("Give me this month's scorecard", "network_kpis", {}),
    ("Are trains running on time lately?", "network_kpis", {}),
    ("what's our punctuality like", "network_kpis", {}),
    ("Overall tonnage and delays, quick view", "network_kpis", {}),
    # delay / ETA
    ("Is the DHN-JNPT coal rake going to make it on time tomorrow?", "predict_delay", {"origin": "DHN", "destination": "JNPT"}),
    ("When will my boxes from Mundra get to Dadri?", "predict_delay", {"origin": "MUN", "destination": "DER"}),
    ("arrival time for steel ex Rourkela to Vizag", "predict_delay", {"origin": "ROU", "destination": "VSKP"}),
    ("how delayed will Korba to Chennai cement be on friday", "predict_delay", {"origin": "KRBA", "destination": "MAS", "commodity": "Cement"}),
    ("ETA pls: talcher -> paradip, 4000 t coal", "predict_delay", {"origin": "TLHR", "destination": "PRDP"}),
    ("Will urea leaving Kandla reach Ludhiana late?", "predict_delay", {"origin": "GIMB", "destination": "LDH", "commodity": "Fertilizer"}),
    ("dhanbaad to nhava sheva, how late?", "predict_delay", {"origin": "DHN", "destination": "JNPT"}),
    ("Bangalore to Kolkata car rake, expected delay?", "predict_delay", {"origin": "SBC", "destination": "HWH", "commodity": "Automobiles"}),
    ("How many hours will grain from Ludhiana take to reach Guwahati", "predict_delay", {"origin": "LDH", "destination": "GHY", "commodity": "Foodgrains"}),
    ("risk of lateness HWH to CSMT next monday", "predict_delay", {"origin": "HWH", "destination": "CSMT"}),
    # route
    ("Which way should cement from Korba to Chennai go?", "plan_route", {"origin": "KRBA", "destination": "MAS"}),
    ("Suggest a safer path, Talcher to Delhi", "plan_route", {"origin": "TLHR", "destination": "DLI"}),
    ("routing options between Nagpur and Howrah", "plan_route", {"origin": "NGP", "destination": "HWH"}),
    ("Pick the quickest line for containers from JNPT to Dadri", "plan_route", {"origin": "JNPT", "destination": "DER"}),
    ("how do I get iron ore from Rourkela to Visakhapatnam avoiding delays", "plan_route", {"origin": "ROU", "destination": "VSKP"}),
    ("alternate corridor from Mundra to Ludhiana?", "plan_route", {"origin": "MUN", "destination": "LDH"}),
    # allocation
    ("Match our empty rakes to the 30 open orders", "assign_rakes", {"max_indents": 30}),
    ("Do the rake allocation for the East region", "assign_rakes", {"region": "East"}),
    ("Who should take each pending indent?", "assign_rakes", {}),
    ("run assignment for 50 indents, distance only", "assign_rakes", {"max_indents": 50, "use_ml_costs": False}),
    ("Optimise which wagons serve which customers today", "assign_rakes", {}),
    # consolidation
    ("Plan a milk run out of JNPT picking up Pune 1200 t and Surat 800 t", "consolidate_pickups", {"depot": "JNPT"}),
    ("depot Nagpur, collect 900t at Itarsi and 1100t at Bhusawal", "consolidate_pickups", {"depot": "NGP"}),
    ("Combine small loads at Salem and Bengaluru starting from Chennai", "consolidate_pickups", {"depot": "MAS"}),
    ("one rake from HWH to pick up at ASN 1500 tons, DHN 1200 tons", "consolidate_pickups", {"depot": "HWH"}),
    # bottlenecks
    ("Where are we most fragile?", "find_bottlenecks", {}),
    ("list the 5 most critical junctions", "find_bottlenecks", {"top_n": 5}),
    ("Which hubs choke the network?", "find_bottlenecks", {}),
    ("where should we add capacity first", "find_bottlenecks", {}),
    # closures
    ("Mughalsarai is shut tomorrow, what breaks?", "what_if_closure", {"stations": ["DDU"]}),
    ("Simulate a block on the Itarsi-Nagpur section", "what_if_closure", {"segments": [["ET", "NGP"]]}),
    ("what if a derailment closes the BSP to PRYJ line", "what_if_closure", {"segments": [["BSP", "PRYJ"]]}),
    ("Kanpur closed for a day - impact?", "what_if_closure", {"stations": ["CNB"]}),
    ("flooding at Howrah, how many flows reroute?", "what_if_closure", {"stations": ["HWH"]}),
    # demand
    ("How much fertiliser will we load in the next two weeks?", "forecast_demand", {"commodity": "Fertilizer", "days": 14}),
    ("container volumes next month?", "forecast_demand", {"commodity": "Containers", "days": 28}),
    ("Forecast total bookings for the coming week", "forecast_demand", {"days": 7}),
    ("Will cement demand rise over the next 21 days", "forecast_demand", {"commodity": "Cement", "days": 21}),
    ("expected coal tonnage next fortnight", "forecast_demand", {"commodity": "Coal", "days": 14}),
    # rake health
    ("Which rakes should go to the workshop first?", "rake_health", {}),
    ("show me rakes likely to break down near Rourkela", "rake_health", {"station": "ROU"}),
    ("Top 15 riskiest rakes", "rake_health", {"top_n": 15}),
    ("fleet condition report", "rake_health", {}),
    # nearby
    ("What terminals are within 120 km of Kolkata?", "stations_near", {"station": "HWH", "radius_km": 120.0}),
    ("anything close to Pune?", "stations_near", {"station": "PUNE"}),
    ("stations in a 300km radius around NGP", "stations_near", {"station": "NGP", "radius_km": 300.0}),
]

# multi-turn: (context from the previous turn, follow-up question, expected tool, expected args)
FOLLOWUPS = [
    ({"tool": "predict_delay", "args": {"origin": "DHN", "destination": "JNPT", "commodity": "Coal"}},
     "and for cement?", "predict_delay", {"origin": "DHN", "destination": "JNPT", "commodity": "Cement"}),
    ({"tool": "predict_delay", "args": {"origin": "DHN", "destination": "JNPT", "commodity": "Coal"}},
     "what about to Delhi instead", "predict_delay", {"origin": "DHN", "destination": "DLI"}),
    ({"tool": "plan_route", "args": {"origin": "TLHR", "commodity": "Coal"}, "pending": True},
     "to Delhi", "plan_route", {"origin": "TLHR", "destination": "DLI"}),
    ({"tool": "forecast_demand", "args": {"commodity": "Coal", "days": 28}},
     "and containers?", "forecast_demand", {"commodity": "Containers"}),
    ({"tool": "forecast_demand", "args": {"commodity": "Coal", "days": 28}},
     "same for 7 days", "forecast_demand", {"commodity": "Coal", "days": 7}),
    ({"tool": "what_if_closure", "args": {"stations": ["DDU"]}},
     "what about Kanpur", "what_if_closure", {"stations": ["CNB"]}),
    ({"tool": "stations_near", "args": {"station": "HWH", "radius_km": 200.0}},
     "and within 80 km?", "stations_near", {"station": "HWH", "radius_km": 80.0}),
    ({"tool": "assign_rakes", "args": {"max_indents": 60}},
     "now just the South region", "assign_rakes", {"region": "South"}),
]
