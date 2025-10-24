from parser_835_v2 import EDI835Parser

samples = [
    "ISA*00*          *00*          *ZZ*HUMANA         *ZZ*AV09311993     *240902*0332*^*00501*997286675*0*P*>",
    "ISA*00*          *00*          *ZZ*HUMANA         *ZZ*AV09311993     *240902*0332*^*00501*997286675*0*P*>",
    "ISA*00*          *00*          *ZZ*VACCN          *ZZ*GATE0152       *240828*0432*^*00501*126974674*0*P*>",
    "ISA*00*          *00*          *ZZ*20934          *ZZ*AV09311993     *240828*0733*^*00501*993293798*0*P*>",
    "ISA*00*          *00*          *ZZ*20934          *ZZ*AV09311993     *240828*0733*^*00501*993293798*0*P*>",
    "ISA*00*          *00*          *ZZ*UMR01          *ZZ*GATE0152       *240828*0834*^*00501*127175858*0*P*>",
    "ISA*00*          *00*          *ZZ*87726          *ZZ*GATE0152       *240828*1236*^*00501*127268923*0*P*>",
    "ISA*00*          *00*          *ZZ*87726          *ZZ*GATE0152       *240828*1236*^*00501*127268923*0*P*>",
    "ISA*00*          *00*          *ZZ*87726          *ZZ*GATE0152       *240828*1334*^*00501*127585054*0*P*>",
    "ISA*00*          *00*          *ZZ*68024          *30*370645239      *240829*1715*^*00501*227105772*0*P*>",
    "ISA*00*          *00*          *ZZ*1341858379     *30*370645239      *240829*1715*^*00501*227105773*0*P*>",
    "ISA*00*          *00*          *28*06101          *29*CHA075277      *240829*2157*^*00501*424200057*0*P*>",
    "ISA*00*          *00*          *28*06101          *29*CHA075277      *240829*2157*^*00501*424200057*0*P*>",
    "ISA*00*          *00*          *ZZ*807050000000000*ZZ*870426777      *240830*0501*^*00501*000022175*1*P*>",
    "ISA*00*          *00*          *ZZ*G00121         *ZZ*AV09311993     *240831*0832*^*00501*996373072*0*P*>",
    "ISA*00*          *00*          *ZZ*AETNA          *ZZ*AV09311993     *240826*0331*^*00501*991030753*0*P*>",
    "ISA*00*          *00*          *ZZ*AETNA          *ZZ*AV09311993     *240826*0331*^*00501*991030753*0*P*>",
    "ISA*00*          *00*          *ZZ*87726          *ZZ*GATE0152       *240827*0133*^*00501*126100360*0*P*>",
    "ISA*00*          *00*          *ZZ*87726          *ZZ*GATE0152       *240827*0133*^*00501*126100360*0*P*>"
]

for i, sample in enumerate(samples, 1):
    parser = EDI835Parser('dummy', 'dummy')
    parser._detect_delimiters(sample)
    elements = parser.parse_segment(sample)
    parser.process_isa_segment(elements)
    print(f"Sample {i}:")
    print(f"  Delimiters: seg='{parser.segment_term}', elem='{parser.element_sep}', comp='{parser.component_sep}'")
    isa_fields = {k: v for k, v in parser.current_claim.items() if k.startswith('isa_')}
    print(f"  ISA fields: {isa_fields}")
    print()