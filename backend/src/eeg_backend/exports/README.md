# Standard recording exports

pyEDFlib 0.1.42 writes EDF+ (16 bit) and BDF+ (24 bit). Raw float64 files remain unchanged. Blocks are validated, scanned, explicitly quantized and read back before publication. Signal memory is bounded by block size; annotations are bounded by configured count/byte limits and cached by EDFlib until close.

The pinned writer/reader wrappers incorrectly convert microseconds using 100 instead of 10. The adapter calls the checked native setter with 100 ns units and reconstructs start time from native fields. The standard start uses 100 µs precision to match EDFlib annotation time resolution; the exact first raw timestamp is preserved in UTF-8 metadata. Independent edfio verifies the actual standard file time.

UTF-8 metadata is split into <=40 byte annotations with 22 byte M/E/R sequence prefixes; located markers also have readable MARKER annotations. Uniform nominal sample timing is used; original host timestamps remain in internal records.
