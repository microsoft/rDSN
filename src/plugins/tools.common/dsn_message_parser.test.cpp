/*
 * The MIT License (MIT)
 *
 * Copyright (c) 2015 Microsoft Corporation
 *
 * -=- Robust Distributed System Nucleus (rDSN) -=-
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in
 * all copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
 * THE SOFTWARE.
 */

#include "dsn_message_parser.h"
#include "http_message_parser.h"
#include <gtest/gtest.h>
#include <cstring>
#include <limits>
#include <memory>
#include <string>

using namespace dsn;

namespace
{

void init_header(message_header &header)
{
    header = message_header();
    header.hdr_length = sizeof(message_header);
    header.hdr_crc32 = CRC_INVALID;
    header.body_crc32 = CRC_INVALID;
    header.body_length = 0;
    header.context.u.is_request = 1;
    header.context.u.serialize_format = DSF_THRIFT_BINARY;
    const char rpc_name[] = "RPC_TEST";
    memcpy(header.rpc_name, rpc_name, sizeof(rpc_name));
}

void set_reader_header(message_reader &reader, const message_header &header)
{
    char *buffer = reader.read_buffer_ptr(sizeof(header));
    memcpy(buffer, &header, sizeof(header));
    reader.mark_read(sizeof(header));
}

message_ex* parse_http(http_message_parser& parser,
                       message_reader& reader,
                       const std::string& input,
                       int& read_next)
{
    auto* buffer = reader.read_buffer_ptr(static_cast<unsigned int>(input.size()));
    std::memcpy(buffer, input.data(), input.size());
    reader.mark_read(static_cast<unsigned int>(input.size()));
    return parser.get_message_on_receive(&reader, read_next);
}

}

TEST(tools_common, dsn_message_parser_rejects_non_terminated_names)
{
    message_header header;
    int read_next = 0;

    init_header(header);
    memset(header.rpc_name, 'r', sizeof(header.rpc_name));
    dsn_message_parser parser;
    message_reader reader(4096);
    set_reader_header(reader, header);
    ASSERT_EQ(nullptr, parser.get_message_on_receive(&reader, read_next));
    ASSERT_EQ(-1, read_next);

    init_header(header);
    memset(header.server.error_name, 'e', sizeof(header.server.error_name));
    parser.reset();
    message_reader reader2(4096);
    set_reader_header(reader2, header);
    ASSERT_EQ(nullptr, parser.get_message_on_receive(&reader2, read_next));
    ASSERT_EQ(-1, read_next);
}

TEST(tools_common, dsn_message_parser_rejects_invalid_serialization_format)
{
    message_header header;
    init_header(header);
    header.context.u.serialize_format = DSF_INVALID;
    dsn_message_parser parser;
    message_reader reader(4096);
    set_reader_header(reader, header);

    int read_next = 0;
    EXPECT_EQ(nullptr, parser.get_message_on_receive(&reader, read_next));
    EXPECT_EQ(-1, read_next);
}

TEST(tools_common, http_rpc_checks_browser_origin_before_dispatch)
{
    const std::string post = "POST /DSF_THRIFT_JSON/0/RPC_TEST HTTP/1.1\r\n";
    for (const auto* origin : {"", "Origin: https://other.example\r\n"})
    {
        http_message_parser parser;
        message_reader reader(4096);
        int read_next = 0;
        EXPECT_EQ(nullptr, parse_http(parser, reader, post + origin +
                                    "Content-Type: text/plain\r\nContent-Length: 0\r\n\r\n",
                                    read_next));
        EXPECT_EQ(-1, read_next);
    }

    http_message_parser parser;
    message_reader reader(4096);
    int read_next = 0;
    ASSERT_EQ(nullptr, parse_http(parser, reader, post + "Or", read_next));
    ASSERT_GE(read_next, 0);
    ASSERT_EQ(nullptr, parse_http(parser, reader, "igin: https://console.", read_next));
    ASSERT_GE(read_next, 0);
    std::unique_ptr<message_ex> request(parse_http(
        parser, reader, "example\r\nContent-Length: 0\r\n\r\n", read_next));
    ASSERT_NE(nullptr, request);
    EXPECT_EQ("https://console.example", request->http_origin);
    EXPECT_STREQ("RPC_TEST", request->header->rpc_name);
}

TEST(tools_common, approved_http_preflight_has_no_rpc_to_dispatch)
{
    http_message_parser parser;
    message_reader reader(4096);
    int read_next = 0;
    std::unique_ptr<message_ex> request(parse_http(
        parser, reader,
        "OPTIONS / HTTP/1.1\r\nOrigin: https://console.example\r\n"
        "Access-Control-Request-Method: POST\r\n\r\n", read_next));
    ASSERT_NE(nullptr, request);
    ASSERT_TRUE(request->http_preflight);
    EXPECT_STREQ("", request->header->rpc_name);

    std::unique_ptr<message_ex> response(request->create_response());
    parser.prepare_on_send(response.get());
    message_parser::send_buf buffer;
    ASSERT_EQ(1, parser.get_buffers_on_send(response.get(), &buffer));
    const std::string headers(static_cast<const char*>(buffer.buf), buffer.sz);
    EXPECT_NE(std::string::npos, headers.find("HTTP/1.1 204 No Content\r\n"));
    EXPECT_NE(std::string::npos, headers.find("Access-Control-Allow-Origin: https://console.example\r\n"));
}

TEST(tools_common, http_reset_does_not_carry_messages_between_datagrams)
{
    http_message_parser parser;
    message_reader reader(4096);
    int read_next = 0;
    const std::string post = "POST /DSF_THRIFT_JSON/0/RPC_TEST HTTP/1.1\r\n"
                             "Content-Type: application/json\r\nContent-Length: 0\r\nid: ";
    const std::unique_ptr<message_ex> first(parse_http(
        parser, reader, post + "1\r\n\r\n" + post + "2\r\n\r\n", read_next));
    ASSERT_NE(nullptr, first);
    EXPECT_EQ(1u, first->header->id);

    parser.reset();
    const std::unique_ptr<message_ex> next(parse_http(parser, reader, post + "3\r\n\r\n", read_next));
    ASSERT_NE(nullptr, next);
    EXPECT_EQ(3u, next->header->id);
}

TEST(tools_common, message_reader_rejects_overflow_read_size)
{
    message_reader reader(16);
    ASSERT_NE(nullptr, reader.read_buffer_ptr(8));
    reader.mark_read(8);

    ASSERT_EQ(nullptr,
              reader.read_buffer_ptr((std::numeric_limits<unsigned int>::max)() - 7));
    ASSERT_EQ(8u, reader._buffer_occupied);
    ASSERT_EQ(8u, reader.read_buffer_capacity());
}
