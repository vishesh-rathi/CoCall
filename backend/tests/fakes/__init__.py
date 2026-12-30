"""In-process stand-ins at the app's seams, shared by every test that needs one: one module per
protocol (or vendor API) they satisfy. Test modules import these, never each other."""
